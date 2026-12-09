"""The frozen carry rule (config/carry-rule.json) applied to the logged hours, and the daily no-peeking report.

Position: short 1 BIP + long q = 0.01 BTC spot for the whole window. Until T_end the output is `render_report`:
per-block coverage, mean rate and gross dollars per contract under "NO CONCLUSION", never R or a verdict.
`write_verdict` is the single look: it refuses before T_end + 2 h, writes VERDICT.md once, and refuses when the
records or the lock do not prove the rule was frozen before the first record. Standard library only.

CLI:  python -m ewbot.carry.evaluate report  --data-dir DIR
      python -m ewbot.carry.evaluate verdict --data-dir DIR [--formula-change]"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ewbot.carry import proxy

HOUR = 3600
ROOT = Path(__file__).resolve().parents[3]
RULE_PATH = ROOT / "config" / "carry-rule.json"
LOCK_PATH = ROOT / "carry.lock"
SETTLE_SECONDS = 2 * HOUR  # an hour with no candle is written (as closed) only this long after it ended


class RuleUnset(Exception):
    """The rule's T0 is still the placeholder: the freeze has not run."""


class Refused(Exception):
    """The verdict is refused (too early, written already, or the rule's history is not clean)."""


# ---------------------------------------------------------------- time and rule

def parse_ts(text: str) -> int:
    """Unix seconds of an ISO-8601 UTC timestamp ('2026-12-09T22:00:00Z', fractional seconds allowed)."""
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


def iso(epoch: int | float) -> str:
    return datetime.fromtimestamp(int(epoch), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def rule_t0(rule: dict) -> int:
    """T0 as unix seconds; RuleUnset unless t0_utc is a 00:00 UTC timestamp."""
    raw = rule.get("t0_utc")
    try:
        t0 = parse_ts(raw)
    except (TypeError, ValueError, AttributeError):
        raise RuleUnset(f"t0_utc is {raw!r}: run `python -m ewbot.carry.freeze` once, after review") from None
    if t0 % 86400:
        raise RuleUnset(f"t0_utc {raw!r} is not a 00:00 UTC timestamp")
    return t0


def rule_t_end(rule: dict) -> int:
    return rule_t0(rule) + rule["window_days"] * 86400


def load_rule(path: Path = RULE_PATH) -> dict:
    """The rule with a valid T0, or RuleUnset."""
    rule = json.loads(Path(path).read_text(encoding="utf-8"))
    rule_t0(rule)
    return rule


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- records

@dataclass
class Records:
    samples: list[dict] = field(default_factory=list)
    hours: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    bad_lines: int = 0

    def all_ts(self) -> list[int]:
        return [parse_ts(r["ts"]) for r in (*self.samples, *self.hours, *self.errors) if r.get("ts")]


def read_records(data_dir: Path) -> Records:
    """Every samples-*.jsonl and errors-*.jsonl line of the data branch, oldest file first, in file order."""
    rec = Records()
    for path in sorted(Path(data_dir).glob("samples-*.jsonl")) + sorted(Path(data_dir).glob("errors-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                kind = obj["kind"]
            except (ValueError, KeyError, TypeError):
                rec.bad_lines += 1
                continue
            if kind == "sample":
                rec.samples.append(obj)
            elif kind == "hour":
                rec.hours.append(obj)
            elif kind == "error":
                rec.errors.append(obj)
    return rec


# ---------------------------------------------------------------- hourly rows

@dataclass
class Row:
    end: int  # hour_end, unix seconds
    line: dict | None  # the `hour` record
    official: float | None
    proxy: float | None  # the proxy rate of the hour (its previous rate is the official one when present)
    used: float = 0.0  # rate the rule charges
    source: str = "none"  # official | proxy | none
    closed: bool = False  # an hour line with no BIP candle and no official rate
    pending: bool = False  # no hour line and no rate yet, too recent to call a gap
    F: float | None = None  # BIP close at the hour's end (carried forward over a missing line)
    H: float | None = None  # BIP high of the hour
    S: float | None = None  # spot close
    m: float | None = None  # logged short overnight margin rate

    @property
    def open(self) -> bool:
        return not self.closed and not self.pending


def _float(value) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def settled_end(now: int) -> int:
    """The last hour_end old enough that a missing hour line means data was lost, not that it is still coming."""
    return (now - SETTLE_SECONDS) // HOUR * HOUR


def build_rows(rule: dict, rec: Records, last_end: int, settled: int) -> tuple[list[Row], bool, float | None]:
    """Rows hour by hour from the first hour known (or T0) to `last_end`; the proxy chain runs through all of them.
    Returns (rows, proxy_ok, median |proxy - official|). The proxy counts only when that median is within the rule's
    limit; with no hour that has both it is unproven and does not count."""
    official: dict[int, float] = {}
    margin: dict[int, float] = {}
    for s in rec.samples:  # the latest line of a funding_time wins (a `revised` one supersedes the first sighting)
        try:
            ft = parse_ts(s["funding_time"])
        except (KeyError, TypeError, ValueError):
            continue
        rate = _float(s.get("funding_rate"))
        if rate is not None:
            official[ft] = rate
        m = _float(s.get("margin_overnight_short"))
        if m is not None:
            margin[ft] = m
    lines: dict[int, dict] = {}
    for h in rec.hours:  # one line per hour: the first one is kept
        lines.setdefault(parse_ts(h["hour_end"]), h)
    known = list(official) + list(lines)
    if not known:
        return [], False, None
    t0 = rule_t0(rule)
    start = min(min(known), t0)
    rows: list[Row] = []
    prev: float | None = None
    last_f = last_s = last_m = None
    errors = []
    for end in range(start, last_end + 1, HOUR):
        line, off = lines.get(end), official.get(end)
        prx = proxy.proxy_rate(_float(line.get("proxy_premium")) if line else None, prev)
        row = Row(end=end, line=line, official=off, proxy=prx)
        row.closed = line is not None and off is None and line.get("bip_n_minutes") == 0
        row.pending = line is None and off is None and end > settled
        if line is not None:
            row.F, row.H, row.S = _float(line.get("bip_close")), _float(line.get("bip_high")), _float(line.get("spot_close"))
        row.F = last_f if row.F is None else row.F
        row.S = last_s if row.S is None else row.S
        row.m = margin.get(end, last_m)
        last_f, last_s, last_m = row.F, row.S, row.m
        if off is not None and prx is not None:
            errors.append(abs(prx - off))
        known_rate = off if off is not None else prx
        if known_rate is not None:
            prev = known_rate
        rows.append(row)
    median = statistics.median(errors) if errors else None
    proxy_ok = median is not None and median <= rule["proxy_max_median_abs_error"]
    for row in rows:
        if row.official is not None:
            row.used, row.source = row.official, "official"
        elif proxy_ok and row.proxy is not None and not row.closed and not row.pending:
            row.used, row.source = row.proxy, "proxy"
    return rows, proxy_ok, median


# ---------------------------------------------------------------- the rule

def _costs(rule: dict, c_spot_fee: float | None = None) -> tuple[float, float]:
    c_fut = rule["c_fut_fee"] + rule["c_fut_slippage"]
    c_spot = (rule["c_spot_fee"] if c_spot_fee is None else c_spot_fee) + rule["c_spot_slippage"]
    return c_fut, c_spot


@dataclass
class Result:
    gross: float = 0.0
    basis: float = 0.0  # B
    round_trip: float = 0.0  # RT
    event_cost: float = 0.0
    events: list[dict] = field(default_factory=list)
    pi: float = 0.0
    capital: float = 0.0  # C
    r: float = 0.0
    blocks: list[dict] = field(default_factory=list)
    open_hours: int = 0
    official_hours: int = 0
    proxy_hours: int = 0
    unfilled_hours: int = 0
    proxy_ok: bool = False
    proxy_median_error: float | None = None
    longest_halt: int = 0
    verdict: str = ""
    reasons: list[str] = field(default_factory=list)


def _guard(rule: dict, now: int | None, test_only: bool) -> None:
    """R and pi_j are the verdict's numbers: the public functions that compute them refuse before T_end + 2 h unless
    a test passes `test_only=True`. (The daily report uses `_simulate` for gross, coverage and mean rate only.)"""
    if not test_only and (now is None or now < rule_t_end(rule) + rule["verdict_delay_hours"] * HOUR):
        raise Refused("R and pi_j are not computed before T_end + 2 h")


def simulate(rule: dict, rows: list[Row], *, now: int | None = None, test_only: bool = False, **kw) -> Result:
    """`_simulate`, refused before T_end + 2 h (`now` is the current time)."""
    _guard(rule, now, test_only)
    return _simulate(rule, rows, **kw)


def _simulate(rule: dict, rows: list[Row], *, beta: float | None = None, c_spot_fee: float | None = None,
              cost_scale: float = 1.0) -> Result:
    """The position over the window rows (T0, T_end]: gross funding, basis, costs, forced re-margins, C, R, blocks.
    `beta`, `c_spot_fee` and `cost_scale` (RT and event costs) exist for the three final-look sensitivity lines."""
    beta = rule["beta"] if beta is None else beta
    c_fut, c_spot = _costs(rule, c_spot_fee)
    q, t0, n_blocks, block_h = rule["q_btc"], rule_t0(rule), rule["blocks"], rule["block_hours"]
    t_end = rule_t_end(rule)
    window = [r for r in rows if t0 < r.end <= t_end]
    res = Result()
    blocks = [{"j": j, "open": 0, "official": 0, "proxy": 0, "unfilled": 0, "gross": 0.0, "event_cost": 0.0,
               "rates": []} for j in range(n_blocks)]
    if not window:
        return res
    anchor = next((r for r in rows if r.end == t0), None)
    f0 = anchor.F if anchor and anchor.F is not None else next((r.F for r in window if r.F is not None), 0.0)
    s0 = anchor.S if anchor and anchor.S is not None else next((r.S for r in window if r.S is not None), f0)
    m_e = anchor.m if anchor and anchor.m is not None else next((r.m for r in window if r.m is not None), 0.0)
    f_e = f0
    entries = [(1 + m_e + beta) * q * f_e]
    run = longest = 0
    for r in window:
        b = blocks[min((r.end - t0 - 1) // HOUR // block_h, n_blocks - 1)]
        if r.closed:
            run += 1
            longest = max(longest, run)
            continue
        run = 0
        if r.pending:
            continue
        b["open"] += 1
        res.open_hours += 1
        b["rates"].append(r.used)
        if r.source == "official":
            b["official"] += 1
            res.official_hours += 1
        elif r.source == "proxy":
            b["proxy"] += 1
            res.proxy_hours += 1
        else:
            b["unfilled"] += 1
            res.unfilled_hours += 1
        g = r.used * q * (r.F or 0.0)
        b["gross"] += g
        res.gross += g
        m_h = r.m if r.m is not None else m_e
        if r.H is not None and r.H > f_e * (1 + m_e + beta) / (1 + m_h):
            cost = 2 * (c_fut + c_spot) * q * r.H * cost_scale
            b["event_cost"] += cost
            res.event_cost += cost
            res.events.append({"hour_end": iso(r.end), "high": r.H, "cost": cost})
            f_e, m_e = r.H, m_h
            entries.append((1 + m_e + beta) * q * f_e)
    last = next((r for r in reversed(window) if r.F is not None), None)
    f_t = last.F if last else f0
    s_t = last.S if last and last.S is not None else f_t
    res.basis = q * ((f0 - s0) - (f_t - s_t))
    res.round_trip = q * (c_fut * (f0 + f_t) + c_spot * (s0 + s_t)) * cost_scale
    res.pi = res.gross + res.basis - res.round_trip - res.event_cost
    res.capital = max(entries)
    res.r = res.pi / res.capital * 365 / rule["window_days"] if res.capital else 0.0
    res.longest_halt = longest
    for b in blocks:
        b["coverage"] = b["official"] / b["open"] if b["open"] else 0.0
        b["mean_rate"] = statistics.fmean(b["rates"]) if b["rates"] else 0.0
        b["pi"] = b["gross"] - res.round_trip / n_blocks - b["event_cost"]
        del b["rates"]
    res.blocks = blocks
    return res


def structural_issues(rule: dict, rec: Records, res: Result, formula_change: bool) -> list[str]:
    t0, t_end = rule_t0(rule), rule_t_end(rule)
    issues = []
    window = []
    for s in rec.samples:
        try:
            if t0 < parse_ts(s["funding_time"]) <= t_end:
                window.append(s)
        except (KeyError, TypeError, ValueError):
            continue
    for key, name in (("funding_interval", "funding_interval"), ("contract_size", "contract_size")):
        bad = sorted({str(s.get(key)) for s in window if s.get(key) != rule[key]})
        if bad:
            issues.append(f"{name} was {', '.join(bad)} instead of {rule[key]}")
    if formula_change:
        issues.append("a funding formula change was published (declared by the operator)")
    if res.longest_halt > rule["max_halt_hours"]:
        issues.append(f"a halt of {res.longest_halt} h with no BIP candle")
    return issues


def decide(rule: dict, res: Result, issues: list[str]) -> tuple[str, list[str]]:
    """The verdict, in the rule's order: structural, data, STOP, GO, otherwise INCONCLUSIVE."""
    if issues:
        return "INCONCLUSIVE", ["structural: " + "; ".join(issues)]
    reasons = []
    cov = res.official_hours / res.open_hours if res.open_hours else 0.0
    if cov < rule["min_official_coverage"]:
        reasons.append(f"official coverage {cov:.1%} < {rule['min_official_coverage']:.0%}")
    low = [b["j"] + 1 for b in res.blocks if b["coverage"] < rule["min_block_official_coverage"]]
    if low:
        reasons.append(f"official coverage < {rule['min_block_official_coverage']:.0%} in block(s) {low}")
    share = res.unfilled_hours / res.open_hours if res.open_hours else 1.0
    if share > rule["max_unfilled_share"]:
        reasons.append(f"unfilled hours {share:.1%} > {rule['max_unfilled_share']:.0%}")
    if reasons:
        return "INCONCLUSIVE", ["data: " + "; ".join(reasons)]
    positive = sum(1 for b in res.blocks if b["pi"] > 0)
    if res.r < rule["stop_threshold"] or positive <= rule["stop_max_positive_blocks"]:
        return "STOP", [f"R {res.r:.2%}, {positive} of {len(res.blocks)} blocks positive"]
    if res.r >= rule["go_threshold"] and positive >= rule["go_min_positive_blocks"]:
        return "GO", [f"R {res.r:.2%}, {positive} of {len(res.blocks)} blocks positive"]
    return "INCONCLUSIVE", [f"R {res.r:.2%}, {positive} of {len(res.blocks)} blocks positive: between the thresholds"]


def evaluate(rule: dict, rec: Records, *, now: int | None = None, test_only: bool = False,
             formula_change: bool = False) -> Result:
    """The full evaluation over the whole window; refused before T_end + 2 h (see `_guard`)."""
    _guard(rule, now, test_only)
    t_end = rule_t_end(rule)
    rows, ok, median = build_rows(rule, rec, t_end, t_end)
    res = _simulate(rule, rows)
    res.proxy_ok, res.proxy_median_error = ok, median
    res.verdict, res.reasons = decide(rule, res, structural_issues(rule, rec, res, formula_change))
    return res


# ---------------------------------------------------------------- status, gaps, shakedown

def gaps(rows: list[Row]) -> list[dict]:
    """Open hours with no official rate: filled by the proxy, or by nothing (charged 0)."""
    return [{"hour_end": iso(r.end), "filled_by": "proxy" if r.source == "proxy" else None}
            for r in rows if r.open and r.official is None]


def shakedown(rule: dict, rec: Records, rows: list[Row]) -> dict:
    """The acceptance numbers of the 48 hours in (T0 - 48 h, T0] (docs/carry.md). All 48 hours count: an hour with no
    row (logging had not started, or the line was lost) is missing, a closed hour (no BIP candle, no rate) is left
    out, and the official rate must be present in at least expected - 1 of the rest. Logging that started after
    T0 - 48 h fails outright."""
    t0 = rule_t0(rule)
    first = t0 - rule["shakedown_hours"] * HOUR
    by_end = {r.end: r for r in rows}
    hours = range(first + HOUR, t0 + 1, HOUR)
    closed = sum(1 for e in hours if e in by_end and by_end[e].closed)
    expected = len(hours) - closed
    official = sum(1 for e in hours if e in by_end and by_end[e].official is not None)
    stamps = rec.all_ts()
    first_record = min(stamps) if stamps else None
    per_hour: dict[int, set] = {}
    for s in rec.samples:
        try:
            ft = parse_ts(s["funding_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if first < ft <= t0:
            per_hour.setdefault(ft, set()).add(s["funding_time"])
    errs = [abs(by_end[e].proxy - by_end[e].official) for e in hours
            if e in by_end and by_end[e].official is not None and by_end[e].proxy is not None]
    median = statistics.median(errs) if errs else None
    out = {
        "expected": expected, "closed": closed, "official": official, "missing": expected - official,
        "official_ok": expected > 0 and official >= expected - 1,
        "first_record_ts": first_record,
        "started_in_time": first_record is not None and first_record <= first,
        "one_funding_time_per_hour": bool(per_hour) and all(len(v) == 1 and ft % HOUR == 0 for ft, v in per_hour.items()),
        "proxy_median_error": median,
        "proxy_ok": median is not None and median <= rule["proxy_max_median_abs_error"],
    }
    out["accepted"] = all(out[k] for k in ("official_ok", "started_in_time", "one_funding_time_per_hour", "proxy_ok"))
    return out


def build_status(rule: dict, rec: Records, now: int) -> dict:
    t0, t_end = rule_t0(rule), rule_t_end(rule)
    settled = settled_end(now)
    last_end = max([settled, *(parse_ts(h["hour_end"]) for h in rec.hours)])
    rows, ok, median = build_rows(rule, rec, last_end, settled)
    window = [r for r in rows if t0 < r.end <= t_end and r.open]
    ft = [parse_ts(s["funding_time"]) for s in rec.samples if s.get("funding_time")]
    return {
        "v": 1,
        "generated": iso(now),
        "last_sample_ts": max((s["ts"] for s in rec.samples), default=None),
        "last_funding_time": iso(max(ft)) if ft else None,
        "window": {"t0": iso(t0), "t_end": iso(t_end),
                   "state": "shakedown" if now < t0 else ("open" if now < t_end else "ended")},
        "window_to_date": {
            "open": len(window),
            "official": sum(1 for r in window if r.official is not None),
            "proxy": sum(1 for r in window if r.source == "proxy"),
            "unfilled": sum(1 for r in window if r.source == "none"),
        },
        "proxy_median_abs_error": median,
        "proxy_counts": ok,
        "gaps": gaps([r for r in rows if r.end <= settled]),
        "errors_logged": len(rec.errors),
        "bad_lines": rec.bad_lines,
    }


def _bps(rate: float) -> str:
    return f"{rate * 1e4:.3f} bp/h"


def render_report(rule: dict, rec: Records, now: int, *, verdict_written: bool = False) -> str:
    """REPORT.md: per-block coverage, mean rate and gross $ per contract. Never R, never a verdict."""
    t0, t_end = rule_t0(rule), rule_t_end(rule)
    settled = settled_end(now)
    last_end = max([settled, *(parse_ts(h["hour_end"]) for h in rec.hours)]) if rec.hours else settled
    rows, ok, median = build_rows(rule, rec, min(last_end, t_end), settled)
    res = _simulate(rule, rows)
    out = ["# Carry log report", "",
           f"NO CONCLUSION — single look on {iso(t_end)}", "",
           f"Generated {iso(now)}. Window {iso(t0)} to {iso(t_end)} ({rule['window_days']} days, "
           f"{rule['blocks']} blocks of {rule['block_hours']} h); the {rule['shakedown_hours']} h before T0 are a shakedown.", ""]
    if verdict_written:
        out += ["The single look has been taken: see VERDICT.md.", ""]
    elif now >= t_end:
        out += ["The window has ended. The single look is a manual step (docs/carry.md).", ""]
    sd = shakedown(rule, rec, rows)
    out += ["## Shakedown acceptance", ""]
    first_text = "none yet" if sd["first_record_ts"] is None else iso(sd["first_record_ts"])
    out += [f"Logging must start before T0 - 48 h: first record {first_text}, T0 - 48 h {iso(t0 - rule['shakedown_hours'] * HOUR)}.", ""]
    if now < t0:
        out += ["Shakedown in progress: judge these lines after T0.", ""]
    if sd["first_record_ts"] is not None:
        out += [
            f"- official rate in {sd['official']} of {sd['expected']} expected hours ({sd['closed']} closed hours left out, "
            f"{sd['missing']} missing): {'ok' if sd['official_ok'] else 'NOT ok'} (at most 1 missing)",
            f"- logging started before T0 - 48 h: {'ok' if sd['started_in_time'] else 'NOT ok, logging started after T0 - 48 h'}",
            f"- exactly one funding_time per open hour: {'ok' if sd['one_funding_time_per_hour'] else 'NOT ok'}",
            "- proxy median abs error: " + ("n/a" if sd["proxy_median_error"] is None
                                           else f"{sd['proxy_median_error']:.2e} ({'ok' if sd['proxy_ok'] else 'NOT ok'}, limit "
                                                f"{rule['proxy_max_median_abs_error']:.0e})"),
        ]
        if now >= t0:
            out += ["", "Shakedown: " + ("ACCEPTED" if sd["accepted"] else "NOT accepted: report it, move the trigger to the VPS before T0")]
    else:
        out += ["- no shakedown hours logged yet"]
    out += ["", "## Blocks to date", "",
            "| block | open hours | official | proxy | unfilled | official coverage | mean rate | gross $ per contract |",
            "|---|---|---|---|---|---|---|---|"]
    for b in res.blocks:
        out.append(f"| {b['j'] + 1} | {b['open']} | {b['official']} | {b['proxy']} | {b['unfilled']} | "
                   f"{b['coverage']:.1%} | {_bps(b['mean_rate'])} | {b['gross']:.2f} |")
    out += ["", "Proxy: median abs error vs official "
                + ("n/a" if median is None else f"{median:.2e}")
                + f" ({'counts' if ok else 'does not count yet'}).",
            f"Gap hours so far: {len(gaps([r for r in rows if r.end <= settled]))}; errors logged: {len(rec.errors)}.", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- the single look

def _fmt_result(label: str, res: Result) -> str:
    return (f"{label}: R {res.r:.2%}, Pi ${res.pi:.2f}, C ${res.capital:.2f}, gross ${res.gross:.2f}, "
            f"B ${res.basis:.2f}, RT ${res.round_trip:.2f}, events {len(res.events)} (${res.event_cost:.2f})")


def write_verdict(data_dir: Path, rule: dict, *, rule_sha256: str, lock_commit_ts: int, now: int,
                  formula_change: bool = False) -> Path:
    """Take the single look: refuse unless it is time and the history is clean, then write VERDICT.md once."""
    data_dir = Path(data_dir)
    t0, t_end = rule_t0(rule), rule_t_end(rule)
    if now < t_end + rule["verdict_delay_hours"] * HOUR:
        raise Refused(f"too early: no verdict before {iso(t_end + rule['verdict_delay_hours'] * HOUR)}")
    target = data_dir / "VERDICT.md"
    if target.exists():
        raise Refused("VERDICT.md already exists: the single look has been taken")
    rec = read_records(data_dir)
    stamps = rec.all_ts()
    if not stamps:
        raise Refused("no records")
    if lock_commit_ts >= min(stamps):
        raise Refused(f"the lock commit ({iso(lock_commit_ts)}) is not older than the first record ({iso(min(stamps))})")
    if max(stamps) < t_end + rule["verdict_delay_hours"] * HOUR:
        raise Refused("the newest record is older than T_end + 2 h: the closing hours are not logged yet")
    def in_window(r: dict) -> bool:
        """Written during the window, or about an hour of it (a record written before T0 can still describe it)."""
        key = "funding_time" if r["kind"] == "sample" else "hour_end"
        try:
            described = t0 < parse_ts(r[key]) <= t_end
        except (KeyError, TypeError, ValueError):
            described = False
        return described or t0 <= parse_ts(r["ts"]) <= t_end + rule["verdict_delay_hours"] * HOUR

    foreign = {r.get("rule_sha256") for r in (*rec.samples, *rec.hours) if in_window(r)} - {rule_sha256}
    if foreign:
        raise Refused(f"in-window records carry another rule_sha256: {sorted(map(str, foreign))}")
    res = evaluate(rule, rec, now=now, formula_change=formula_change)
    c_spot_maker = rule["sensitivity"]["spot_maker_fee"]
    rows, _, _ = build_rows(rule, rec, t_end, t_end)
    lines = [
        f"# Carry verdict: {res.verdict}", "",
        f"Taken {iso(now)} on records up to {iso(max(stamps))}. Rule sha256 {rule_sha256}.", "",
        *[f"- {r}" for r in res.reasons], "",
        _fmt_result("Result", res), "",
        f"Hours: {res.open_hours} open, {res.official_hours} official, {res.proxy_hours} proxy, {res.unfilled_hours} unfilled; "
        f"proxy median abs error "
        + ("n/a" if res.proxy_median_error is None else f"{res.proxy_median_error:.2e}")
        + f" ({'counts' if res.proxy_ok else 'does not count'}).", "",
        "| block | open | official | proxy | unfilled | coverage | mean rate | gross $ | pi_j $ |",
        "|---|---|---|---|---|---|---|---|---|",
        *[f"| {b['j'] + 1} | {b['open']} | {b['official']} | {b['proxy']} | {b['unfilled']} | {b['coverage']:.1%} | "
          f"{_bps(b['mean_rate'])} | {b['gross']:.2f} | {b['pi']:.2f} |" for b in res.blocks], "",
        "## Forced re-margin events", "",
        *([f"- {e['hour_end']}: high {e['high']}, cost ${e['cost']:.2f}" for e in res.events] or ["- none"]), "",
        "## Sensitivity (does not change the verdict)", "",
        "- " + _fmt_result(f"spot maker {c_spot_maker:.2%}", simulate(rule, rows, now=now, c_spot_fee=c_spot_maker)),
        "- " + _fmt_result(f"beta {rule['sensitivity']['beta']}", simulate(rule, rows, now=now, beta=rule["sensitivity"]["beta"])),
        "- " + _fmt_result(f"costs amortised over {rule['sensitivity']['amortise_months']} months",
                           simulate(rule, rows, now=now, cost_scale=rule["window_days"] / 365 * 12 / rule["sensitivity"]["amortise_months"])),
        "",
        {"GO": "GO licenses only a separately pre-registered 1-contract pilot.",
         "STOP": "STOP shelves the idea until capital or fees change structurally.",
         "INCONCLUSIVE": "INCONCLUSIVE allows at most one more 180-day window under the identical rule."}[res.verdict],
        "",
    ]
    with open(target, "x", encoding="utf-8") as f:  # exclusive: a second look cannot overwrite the first
        f.write("\n".join(lines))
    return target


def lock_commit_time(root: Path = ROOT) -> int:
    """Committer time of the commit that added carry.lock (git, in the master checkout)."""
    r = subprocess.run(["git", "-C", str(root), "log", "--diff-filter=A", "--format=%ct", "--", "carry.lock"],
                       capture_output=True, text=True, timeout=60)
    stamps = [int(x) for x in r.stdout.split()]
    if r.returncode != 0 or not stamps:
        raise Refused("cannot read the carry.lock commit time from git")
    return min(stamps)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ewbot.carry.evaluate")
    ap.add_argument("command", choices=["report", "verdict"])
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--rule", type=Path, default=RULE_PATH)
    ap.add_argument("--formula-change", action="store_true", help="declare a published funding formula change")
    args = ap.parse_args(argv)
    now = int(datetime.now(UTC).timestamp())
    try:
        rule = load_rule(args.rule)
        if args.command == "report":
            print(render_report(rule, read_records(args.data_dir), now, verdict_written=(args.data_dir / "VERDICT.md").exists()))
            return 0
        lock = json.loads(LOCK_PATH.read_text(encoding="utf-8")) if LOCK_PATH.exists() else {}
        sha = sha256_file(args.rule)
        if lock.get("rule_sha256") != sha:
            raise Refused("config/carry-rule.json does not match carry.lock")
        path = write_verdict(args.data_dir, rule, rule_sha256=sha, lock_commit_ts=lock_commit_time(),
                             now=now, formula_change=args.formula_change)
        print(path.read_text(encoding="utf-8"))
        return 0
    except (RuleUnset, Refused) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
