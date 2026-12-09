"""The hourly carry logger (docs/carry.md): one run of `python -m ewbot.carry.logger --data-dir DIR`.

Reads BIP-20DEC30-CDE's public product record and appends to the data branch's files in DIR:
  samples-YYYY-MM.jsonl  `sample` lines (first sighting of a funding_time, or a changed rate flagged `revised`) and
                         `hour` lines (one per completed hour: candles, the proxy premium)
  errors-YYYY-MM.jsonl   one line per failed run
  status.json, REPORT.md rewritten only when a line was added (REPORT.md: first run after 00:00 UTC)
Product call or schema/sanity failure: an error line, no sample, exit 1. Candle and book failures are soft.
Missing `hour` lines are backfilled on every run, up to 14 days. Records are append-only and raw API strings stay
strings. Standard library only (the job does not run `uv sync`); no Coinbase account call, public endpoints only."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

from ewbot.carry import evaluate as ev
from ewbot.carry import proxy

API = "https://api.coinbase.com/api/v3/brokerage/market"
TIMEOUT = 15
BOOK_TIMEOUT = 5  # the books get one attempt
WAITS = (2, 5, 15)  # four attempts, these waits between them
BACKFILL_DAYS = 14
CANDLE_CHUNK_SECONDS = 5 * 3600  # at most 300 one-minute candles per request (the API returns up to 350)
COMPLETE_LAG = 120  # an hour is complete this many seconds after it ends
MAX_ABS_RATE = 0.01
VERSION = 1

Get = Callable[..., dict]  # get(url) or get(url, timeout=..., attempts=...)


class FetchError(Exception):
    """A request failed on every attempt."""


class SchemaError(Exception):
    """The product response is not what the logger can sample (missing or absurd values)."""


def get_json(url: str, *, opener=urllib.request.urlopen, sleep=time.sleep, timeout: float = TIMEOUT,
             attempts: int = len(WAITS) + 1) -> dict:
    """GET with a 15 s timeout, 4 attempts, waits of 2, 5 and 15 s between them (`timeout` and `attempts` override)."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ewbot-carry"})
            with opener(request, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (OSError, ValueError) as e:  # URLError, HTTPError and timeouts are OSError; bad JSON is ValueError
            last = e
            if attempt < attempts - 1:
                sleep(WAITS[attempt])
    raise FetchError(f"{url}: {attempts} attempts failed, last: {last!r}")


# ---------------------------------------------------------------- parsing

def parse_product(payload: dict, rule: dict) -> dict:
    """The sample fields of a product response, raw strings kept as strings. SchemaError when funding_rate or
    funding_time is missing or unparseable."""
    try:
        fpd = payload["future_product_details"]
        rate, funding_time = fpd["funding_rate"], fpd["funding_time"]
    except (KeyError, TypeError):
        raise SchemaError("no future_product_details.funding_rate / funding_time") from None
    margin_o = fpd.get("overnight_margin_rate") or {}
    margin_i = fpd.get("intraday_margin_rate") or {}
    session = payload.get("fcm_trading_session_details") or {}
    return {
        "product_id": payload.get("product_id", rule["product_id"]),
        "funding_rate": rate,
        "funding_time": funding_time,
        "funding_interval": fpd.get("funding_interval"),
        "index_price": fpd.get("index_price"),
        "price": payload.get("price"),
        "mid_market_price": payload.get("mid_market_price"),
        "settlement_price": fpd.get("settlement_price"),
        "open_interest": fpd.get("open_interest"),
        "contract_size": fpd.get("contract_size"),
        "margin_overnight_long": margin_o.get("long_margin_rate"),
        "margin_overnight_short": margin_o.get("short_margin_rate"),
        "margin_intraday_long": margin_i.get("long_margin_rate"),
        "margin_intraday_short": margin_i.get("short_margin_rate"),
        "session_open": session.get("is_session_open"),
        "session_state": session.get("session_state"),
        "trading_disabled": payload.get("trading_disabled"),
    }


def check_sample(fields: dict, now: int) -> None:
    """Sanity: a parseable finite rate with |rate| < 0.01 and a funding_time that is not in the future."""
    raw = fields["funding_rate"]
    if not isinstance(raw, str) or not raw.strip():
        raise SchemaError(f"funding_rate missing or empty: {raw!r}")
    try:
        rate = Decimal(raw)
    except InvalidOperation:
        raise SchemaError(f"funding_rate unparseable: {raw!r}") from None
    if not rate.is_finite() or abs(rate) >= Decimal(str(MAX_ABS_RATE)):
        raise SchemaError(f"funding_rate out of range: {raw!r}")
    try:
        ft = ev.parse_ts(fields["funding_time"])
    except (TypeError, ValueError, AttributeError):
        raise SchemaError(f"funding_time unparseable: {fields['funding_time']!r}") from None
    if ft > now:
        raise SchemaError(f"funding_time {fields['funding_time']} is in the future")


def parse_book(payload: dict) -> tuple[str | None, str | None]:
    """(best bid, best ask) price strings of a public product_book response; None where absent."""
    try:
        book = payload["pricebook"]
        bid = book["bids"][0]["price"] if book.get("bids") else None
        ask = book["asks"][0]["price"] if book.get("asks") else None
    except (KeyError, TypeError, IndexError):
        return None, None
    return bid, ask


def _book(get: Get, product_id: str) -> tuple[str | None, str | None]:
    """Best bid and ask: one attempt with a 5 s timeout, so a slow book can never cost the sample (None on failure)."""
    url = f"{API}/product_book?{urllib.parse.urlencode({'product_id': product_id, 'limit': 1})}"
    try:
        return parse_book(get(url, timeout=BOOK_TIMEOUT, attempts=1))
    except FetchError:
        return None, None  # soft: null fields


def fetch_candles(get: Get, product_id: str, start: int, end: int) -> list[proxy.Candle]:
    """1-minute candles with start in [start, end] (the API's end is inclusive); FetchError / KeyError on failure."""
    query = urllib.parse.urlencode({"start": start, "end": end, "granularity": "ONE_MINUTE", "limit": 350})
    return proxy.parse_candles(get(f"{API}/products/{product_id}/candles?{query}"))


# ---------------------------------------------------------------- hour lines

def line(base: dict, kind: str, **fields) -> dict:
    """A record: v and kind first, then the run's stamp (ts, run_id, code_sha, rule_sha256), then the fields."""
    return {"v": base["v"], "kind": kind, **{k: v for k, v in base.items() if k != "v"}, **fields}


def hour_record(base: dict, hour_end: int, fut: list[proxy.Candle], spot: list[proxy.Candle]) -> dict:
    fc, sc = proxy.hour_candles(fut, hour_end), proxy.hour_candles(spot, hour_end)
    premium, buckets = proxy.hour_premium(fut, spot, hour_end)
    return line(base, "hour", **{
        "hour_end": ev.iso(hour_end),
        "bip_n_minutes": len(fc),
        "bip_close": fc[-1].close if fc else None,
        "bip_high": max(c.high for c in fc) if fc else None,
        "bip_low": min(c.low for c in fc) if fc else None,
        "bip_volume": sum(c.volume for c in fc) if fc else None,
        "spot_close": sc[-1].close if sc else None,
        "proxy_premium": premium,
        "proxy_buckets": buckets,
    })


def missing_hours(rec: ev.Records, now: int) -> list[int]:
    """Completed hours (up to 14 days back, from the first hour logged) that have no `hour` line yet."""
    known = [ev.parse_ts(s["funding_time"]) for s in rec.samples if s.get("funding_time")]
    known += [ev.parse_ts(h["hour_end"]) for h in rec.hours]
    if not known:
        return []
    last = (now - COMPLETE_LAG) // 3600 * 3600
    start = max(min(known), last - BACKFILL_DAYS * 86400)
    have = {ev.parse_ts(h["hour_end"]) for h in rec.hours}
    return [e for e in range(start, last + 1, 3600) if e not in have]


def build_hours(get: Get, rule: dict, base: dict, missing: list[int], now: int) -> list[dict]:
    """`hour` lines for the missing hours. A candle failure writes nothing for that chunk (the next run retries it);
    an hour with no BIP candle is written (as closed) only 2 h after it ended, so a late candle cannot make a false gap."""
    out: list[dict] = []
    todo = sorted(missing)
    while todo:
        chunk = [e for e in todo if e - todo[0] < CANDLE_CHUNK_SECONDS]
        todo = todo[len(chunk):]
        start, end = chunk[0] - 3600, chunk[-1]
        try:
            fut = fetch_candles(get, rule["product_id"], start, end)
            spot = fetch_candles(get, rule["spot_product_id"], start, end)
        except (FetchError, KeyError, ValueError, TypeError):
            continue
        for e in chunk:
            rec = hour_record(base, e, fut, spot)
            if rec["bip_n_minutes"] == 0 and e > ev.settled_end(now):
                continue
            out.append(rec)
    return out


# ---------------------------------------------------------------- files

def _month(now: int) -> str:
    return datetime.fromtimestamp(now, UTC).strftime("%Y-%m")


def append_lines(path: Path, records: list[dict]) -> None:
    if not records:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))


def telegram_notify(text: str) -> bool:
    """One Telegram line, from the step's TELEGRAM secrets; never raises, False when it did not go out."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    try:
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20):
            return True
    except Exception:  # noqa: BLE001 - an alert that cannot be sent must not fail the run
        return False


# ---------------------------------------------------------------- the run

def run(data_dir: Path, *, now: int, get: Get, rule: dict, rule_sha256: str, code_sha: str, run_id: str,
        notify: Callable[[str], object] | None = None, run_url: str = "") -> int:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    month = _month(now)
    samples_path, errors_path = data_dir / f"samples-{month}.jsonl", data_dir / f"errors-{month}.jsonl"
    base = {"v": VERSION, "ts": ev.iso(now), "run_id": run_id, "code_sha": code_sha, "rule_sha256": rule_sha256}
    new_lines = 0

    try:
        product = get(f"{API}/products/{rule['product_id']}")
        fields = parse_product(product, rule)
        check_sample(fields, now)
    except (FetchError, SchemaError) as e:
        append_lines(errors_path, [line(base, "error", stage="product", message=str(e))])
        print(f"carry: {e}", file=sys.stderr)
        return 1

    rec = ev.read_records(data_dir)
    seen: dict[int, Decimal] = {}
    for s in rec.samples:
        try:
            seen[ev.parse_ts(s["funding_time"])] = Decimal(s["funding_rate"])
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
    ft = ev.parse_ts(fields["funding_time"])
    revised = ft in seen
    if not revised or seen[ft] != Decimal(fields["funding_rate"]):
        bid, ask = _book(get, rule["product_id"])
        sbid, sask = _book(get, rule["spot_product_id"])
        sample = line(base, "sample", **fields, bip_bid=bid, bip_ask=ask, spot_bid=sbid, spot_ask=sask)
        if revised:
            sample["revised"] = True
        append_lines(samples_path, [sample])
        rec.samples.append(sample)
        new_lines += 1

    hours = build_hours(get, rule, base, missing_hours(rec, now), now)
    append_lines(samples_path, hours)
    rec.hours.extend(hours)
    new_lines += len(hours)

    status_path, report_path = data_dir / "status.json", data_dir / "REPORT.md"
    try:
        previous = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    today = ev.iso(now)[:10]
    new_day = previous.get("report_date") != today
    if new_lines or new_day:
        status = ev.build_status(rule, rec, now)
        status["report_date"] = today if new_day else previous.get("report_date")
        if new_day:
            report_path.write_text(ev.render_report(rule, rec, now, verdict_written=(data_dir / "VERDICT.md").exists()),
                                   encoding="utf-8")
            settled = ev.settled_end(now)
            day_gaps = [g for g in status["gaps"] if settled - 86400 < ev.parse_ts(g["hour_end"]) <= settled]
            if day_gaps and notify is not None:
                filled = sum(1 for g in day_gaps if g["filled_by"])
                notify(f"[ewbot carry] gap in the last day: {len(day_gaps)} open hour(s) without an official rate, "
                       f"{filled} filled by the proxy" + (f"\n{run_url}" if run_url else ""))
        status_path.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    print(f"carry: funding_time {fields['funding_time']} rate {fields['funding_rate']}, {new_lines} line(s) added")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ewbot.carry.logger")
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--rule", type=Path, default=ev.RULE_PATH)
    args = ap.parse_args(argv)
    try:
        rule = ev.load_rule(args.rule)  # the unset placeholder fails closed: no records
    except ev.RuleUnset as e:
        print(f"carry: refusing to log, {e}", file=sys.stderr)
        return 2
    env = os.environ
    return run(args.data_dir, now=int(datetime.now(UTC).timestamp()), get=get_json, rule=rule,
               rule_sha256=ev.sha256_file(args.rule), code_sha=env.get("CARRY_CODE_SHA") or env.get("GITHUB_SHA") or "unknown",
               run_id=env.get("GITHUB_RUN_ID") or "local", notify=telegram_notify, run_url=env.get("CARRY_RUN_URL", ""))


if __name__ == "__main__":
    raise SystemExit(main())
