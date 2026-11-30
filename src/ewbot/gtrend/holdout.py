"""Stage 3 of strategy G (Plan 9 spec 4, 5.3): holdout-g.lock, strategy G's own file of bars from 2024 on, and the one run.

create_lock writes <project root>/holdout-g.lock BEFORE any bar from 2024-01-01 on is fetched or read, from stage 1's and
stage 2's reports only: a stage 2 that passed (its verdict decided again from its own numbers), run on that very stage-1
report, on the cached bars before 2024 as they are now, with config.py, rules.py and engine.py unchanged since stage 1. The
lock fixes the candidate, every fixed value, the sha256 of each gtrend file and of each strategy-A module gtrend imports, the
bars before 2024, both reports, the holdout's start, the warm-up start, its last bar (the last complete hour at lock time,
read from the clock: no data is read for it), the instant of criterion 6, the criteria and their digest. It refuses a dirty
tracked tree and a last bar before 2026-11-21 23:00 UTC. The user commits it.

Bars from 2024 on live in data/cache/BTC-USD_1h_g.parquet, never in A's cache. fetch_holdout_bars and load_holdout_bars work
only for a valid lock that is committed as written; load_holdout_bars also needs unlock_holdout_g=True, and this module is
the only one that passes it.

run_holdout runs ONCE, after the user's approval (confirm=True): it fetches the bars, records the attempt (the sha256 and the
missing hours of the fetched bars) in the lock and COMMITS it, runs the locked candidate with the base costs and with fee and
slippage x 1.5 (both from 10,000, flat at 2024-01-01 00:00 UTC, with the 30% loss limit), writes first_run and commits
again. A lock that holds an attempt does not run again; only an attempt that produced no result at all may be retried, with
retry=True, after the user's approval. More than 125 missing hours: no attempt, no run.

Verdict (all six): return > 0; max drawdown <= 30%; Sharpe and Calmar above buy & hold of the same window with the same fee
and slippage; return > 0 with the costs x 1.5; equity at 2026-09-21 00:00 UTC above 10,000 on the base run. The window
2026-09-21 .. 2026-11-21 is described and decides nothing."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ewbot.backtest.benchmarks import buy_hold
from ewbot.backtest.metrics import compute_metrics
from ewbot.data.candles import fill_gaps
from ewbot.data.coinbase_history import fetch_1h
from ewbot.gtrend.config import (
    ATR_BARS,
    ATR_STOP_MULT,
    BAR,
    COST_MULT,
    COSTS,
    HOLDOUT_MAX_MISSING_HOURS,
    HOLDOUT_START,
    INITIAL_EQUITY,
    MAX_DD,
    MIN_LAST_BAR_TS,
    REPLAY_ANCHOR,
    RISK,
    SPLIT_TS,
    WINDOW_END_TS,
    exit_bars,
    scaled_costs,
)
from ewbot.gtrend.data import LOCK_KIND, LOCK_VERSION, PRODUCT, bars_sha256, coverage, lock_digest, read_lock, refuse_2024
from ewbot.gtrend.count import A_MODULES, a_module_hashes, gtrend_hashes  # noqa: F401  (A_MODULES: re-exported)
from ewbot.gtrend.engine import SimResult, simulate
from ewbot.gtrend.research import (
    check_a_modules,
    check_frozen,
    file_sha256,
    load_count_report,
    read_committed,
    sides,
    verify_report,
)
from ewbot.types import H1

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # src/ewbot/gtrend/holdout.py -> repository root
LOCK_PATH = PROJECT_ROOT / "holdout-g.lock"
CHUNK_HOURS = 3000  # one saved chunk = 10 requests of 300 bars
CRITERIA = (
    "1: total return > 0",
    "2: max drawdown <= 30%",
    "3: Sharpe > buy & hold's Sharpe over the same window",
    "4: Calmar > buy & hold's Calmar over the same window",
    "5: total return > 0 with fee and slippage x 1.5",
    "6: equity at 2026-09-21 00:00 UTC > 10,000 on the base run",
)
_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

Fetch = Callable[[str, int, int], pd.DataFrame]
Commit = Callable[[Path, str], None]


class HoldoutGError(ValueError):
    """The lock cannot be written, or the holdout cannot run (or run again)."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- what the lock records


def g_cache_file(cache_dir: Path) -> Path:
    return Path(cache_dir) / f"{PRODUCT}_1h_g.parquet"


def config_record(n: int) -> dict[str, Any]:
    """Every fixed value the holdout runs on, for candidate ``n``."""
    return {
        "n": int(n),
        "exit_bars": exit_bars(n),
        "bar_seconds": BAR,
        "atr_bars": ATR_BARS,
        "atr_stop_mult": ATR_STOP_MULT,
        "risk": dataclasses.asdict(RISK),
        "costs": dataclasses.asdict(COSTS),
        "cost_mult": COST_MULT,
        "costs_scaled": dataclasses.asdict(scaled_costs(COST_MULT)),
        "short_funding": 0.0,
        "initial_equity": INITIAL_EQUITY,
        "max_dd": MAX_DD,
        "holdout_max_missing_hours": HOLDOUT_MAX_MISSING_HOURS,
    }


# ----------------------------------------------------------------------------- git and files


def _git(root: Path, *args: str, text: bool = True) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=text, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HoldoutGError(f"git is not available: {exc}") from exc


def _anchor(path: Path) -> tuple[Path, str]:
    """(the nearest existing folder above ``path``, ``path`` relative to it): git runs there, also when the folders in
    between are gone (a report folder that was never created, or was deleted)."""
    p = Path(os.path.abspath(path))
    folder, rel = p.parent, [p.name]
    while not folder.is_dir() and folder != folder.parent:
        rel.insert(0, folder.name)
        folder = folder.parent
    return folder, "/".join(rel)


def committed_text(path: Path) -> str | None:
    """``path``'s content in git HEAD of the working tree it is in; None when it is not committed there."""
    folder, rel = _anchor(path)
    r = _git(folder, "show", f"HEAD:./{rel}")
    return r.stdout if r.returncode == 0 else None


def committed_bytes(path: Path) -> bytes | None:
    """``path``'s exact bytes in git HEAD of the working tree it is in; None when it is not committed there, or when git
    cannot be asked (a report that cannot be checked is not accepted)."""
    folder, rel = _anchor(path)
    try:
        r = _git(folder, "show", f"HEAD:./{rel}", text=False)
    except HoldoutGError:
        return None
    return r.stdout if r.returncode == 0 else None


def ever_committed(path: Path) -> bool:
    """True when ``path`` is in git HEAD or in any commit of the repository's history (any branch or ref), also when the file
    was deleted since. A git failure counts as True: the one-shot guard refuses what it cannot check."""
    if committed_text(path) is not None:
        return True
    folder, rel = _anchor(path)
    r = _git(folder, "log", "--all", "--format=%H", "--", f"./{rel}")
    return r.returncode != 0 or bool(r.stdout.strip())


def refuse_dirty(anchor: Path, *ignore: str) -> None:
    """Refuse tracked files with uncommitted changes in the working tree that holds ``anchor`` (``ignore``: file names next
    to it that may differ)."""
    p = Path(anchor)
    r = _git(p.parent, "status", "--porcelain", "--untracked-files=no", "--", ":/", *[f":!{name}" for name in ignore])
    if r.returncode != 0:
        raise HoldoutGError(f"{p.parent} is not a git working tree: {r.stderr.strip()}")
    dirty = [line[3:] for line in r.stdout.splitlines() if line.strip()]
    if dirty:
        raise HoldoutGError(f"uncommitted changes to tracked files {dirty[:5]}{' ...' if len(dirty) > 5 else ''}: "
                            "strategy G's records are made on a clean tree (commit or discard them)")


def commit_lock(path: Path, message: str) -> None:
    """Commit the lock file, and only it, in the working tree it is in."""
    p = Path(path)
    for args in (("add", "--", p.name), ("commit", "-m", message, "--", p.name)):
        r = _git(p.parent, *args)
        if r.returncode != 0:
            raise HoldoutGError(f"git {args[0]} of {p.name} failed: {(r.stderr or r.stdout).strip()}")


def write_json(path: Path, obj: Any) -> None:
    """Strict JSON, atomically (a temp file next to ``path``, then os.replace)."""
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def committed_lock(lock_path: Path) -> dict[str, Any]:
    """The valid lock at ``lock_path``, refused unless git HEAD holds a lock with the same digest."""
    p = Path(lock_path)
    lock = read_lock(p)
    text = committed_text(p)
    try:
        head = json.loads(text) if text else None
    except ValueError:
        head = None
    if not isinstance(head, dict) or head.get("sha256") != lock["sha256"]:
        raise HoldoutGError(f"{p} is not committed as written: commit the lock before any bar from 2024 on is fetched or read")
    return lock


# ----------------------------------------------------------------------------- the lock


def create_lock(
    pre2024: pd.DataFrame,
    *,
    now_ts: int,
    count_path: Path,
    walkforward_path: Path,
    lock_path: Path = LOCK_PATH,
) -> dict[str, Any]:
    """Write the lock (once). ``pre2024``: the cached bars before 2024-01-01 (data.load_btc_1h)."""
    path, wf_path = Path(lock_path), Path(walkforward_path)
    if path.exists():
        raise HoldoutGError(f"{path} exists: the strategy-G lock is written once")
    if ever_committed(path):
        raise HoldoutGError(f"a strategy-G lock was already written once ({path.name} is in this repository's history or "
                            "in HEAD, even though the file is gone): it is not written again; only the user can decide "
                            "otherwise")
    refuse_2024(pre2024)
    count_rep, count_sha = load_count_report(count_path)  # committed in HEAD and byte-identical, or refused
    check_frozen(count_rep)
    check_a_modules(count_rep)
    wf_bytes = read_committed(wf_path, "stage-2", "stage 2 (`ewbot gtrend walkforward`) comes first", HoldoutGError)
    try:
        wf = json.loads(wf_bytes.decode("utf-8"))
    except ValueError as exc:
        raise HoldoutGError(f"{wf_path} is not JSON: {exc}") from exc
    n = verify_report(wf)
    if wf.get("count_sha256") != count_sha or wf.get("code") != count_rep["code"]:
        raise HoldoutGError("stage 2 was not run on this stage-1 report: the lock binds the stages to each other")
    code = gtrend_hashes()
    if wf.get("gtrend_code") != code:
        raise HoldoutGError("stage 2 ran on other gtrend code than the lock would record: a gtrend source file changed "
                            "after stage 2 ran, so its report cannot be locked (report to the user)")
    data_sha = bars_sha256(pre2024)
    if not data_sha == count_rep["data"]["sha256"] == wf.get("data_sha256"):
        raise HoldoutGError("the cached bars before 2024 are not the ones stages 1 and 2 ran on")
    last_bar = int(now_ts) // H1 * H1 - H1  # the last complete hour, from the clock alone
    if last_bar < MIN_LAST_BAR_TS:
        raise HoldoutGError("the lock's last bar would be before 2026-11-21 23:00 UTC: the holdout must hold the whole "
                            "described window")
    refuse_dirty(path, path.name)
    cov = coverage(pre2024["ts"].to_numpy(dtype=np.int64))
    lock: dict[str, Any] = {
        "kind": LOCK_KIND,
        "version": LOCK_VERSION,
        "product": PRODUCT,
        "n": n,
        "config": config_record(n),
        "criteria": list(CRITERIA),
        "code": code,
        "a_modules": a_module_hashes(),
        "pre2024": {"rows": cov.rows, "missing_hours": cov.missing_hours, "sha256": data_sha},
        "count_sha256": count_sha,
        "walkforward_sha256": hashlib.sha256(wf_bytes).hexdigest(),
        "holdout_start": HOLDOUT_START,
        "replay_anchor": REPLAY_ANCHOR,
        "last_bar_ts": last_bar,
        "split_ts": SPLIT_TS,
        "window_end_ts": WINDOW_END_TS,
    }
    head = _git(path.parent, "rev-parse", "HEAD")
    lock.update(sha256=lock_digest(lock), locked_at=_now(), git_head=head.stdout.strip() if head.returncode == 0 else None,
                attempts=[], first_run=None)
    write_json(path, lock)
    return lock


# ----------------------------------------------------------------------------- strategy G's bars from 2024 on


def _empty() -> pd.DataFrame:
    return pd.DataFrame({"ts": pd.Series(dtype="int64"), **{c: pd.Series(dtype="float64") for c in _COLUMNS[1:]}})


def _standard(df: pd.DataFrame) -> pd.DataFrame:
    df = df[_COLUMNS].astype({"ts": "int64", **{c: "float64" for c in _COLUMNS[1:]}})
    return df.drop_duplicates("ts").sort_values("ts", kind="stable").reset_index(drop=True)


def _read_g(path: Path, last: int) -> pd.DataFrame:
    """The bars of strategy G's file with 2024-01-01 <= ts <= last (the parquet read itself filters)."""
    return _standard(pd.read_parquet(path, engine="pyarrow", columns=_COLUMNS,
                                     filters=[("ts", ">=", HOLDOUT_START), ("ts", "<=", last)]))


def _save(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


def fetch_holdout_bars(cache_dir: Path, *, lock_path: Path = LOCK_PATH, fetch: Fetch = fetch_1h) -> Path:
    """Create or extend strategy G's file with the bars of [2024-01-01, last_bar_ts], in chunks saved as they arrive.
    ``fetch(product, start_ts, end_ts)`` returns the bars with open time in [start_ts, end_ts) (A's fetch_1h). Network: only
    here. Refused unless the lock is valid and committed."""
    lock = committed_lock(lock_path)
    last = int(lock["last_bar_ts"])
    path = g_cache_file(cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    cur = _read_g(path, last) if path.exists() else _empty()
    begin = int(cur["ts"].max()) + H1 if len(cur) else HOLDOUT_START
    end = last + H1
    while begin < end:
        stop = min(begin + CHUNK_HOURS * H1, end)
        page = fetch(PRODUCT, begin, stop)
        page = page[(page["ts"] >= begin) & (page["ts"] < stop)]
        if len(page):
            cur = _standard(pd.concat([cur, page], ignore_index=True))
            _save(cur, path)
        begin = stop
    if not path.exists():
        _save(cur, path)
    return path


def load_holdout_bars(cache_dir: Path, *, unlock_holdout_g: bool = False, lock_path: Path = LOCK_PATH) -> pd.DataFrame:
    """Strategy G's bars from 2024-01-01 to the lock's last bar. Needs unlock_holdout_g=True and a valid, committed lock."""
    if unlock_holdout_g is not True:
        raise HoldoutGError("bars from 2024-01-01 on are read by the holdout only (unlock_holdout_g=True)")
    lock = committed_lock(lock_path)
    path = g_cache_file(cache_dir)
    if not path.is_file():
        raise HoldoutGError(f"{path} not found: the holdout fetches it first")
    return _read_g(path, int(lock["last_bar_ts"]))


def holdout_frame(pre2024: pd.DataFrame, g_bars: pd.DataFrame, last: int) -> tuple[pd.DataFrame, dict[str, Any]]:
    """(the bars the holdout runs on: the warm-up from REPLAY_ANCHOR out of ``pre2024`` plus ``g_bars`` up to ``last``; the
    record of the fetched bars). A missing last hour is added flat at the previous close, like every other missing hour."""
    g = _standard(g_bars)
    g = g[(g["ts"] >= HOLDOUT_START) & (g["ts"] <= last)]
    expected = (last - HOLDOUT_START) // H1 + 1
    record = {"start_ts": HOLDOUT_START, "last_bar_ts": int(last), "rows": int(len(g)),
              "missing_hours": int(expected - len(g)), "sha256": bars_sha256(g)}
    warm = _standard(pre2024)
    warm = warm[(warm["ts"] >= REPLAY_ANCHOR) & (warm["ts"] < HOLDOUT_START)]
    df = pd.concat([warm, g], ignore_index=True)
    if len(df) and int(df["ts"].iloc[-1]) < last:
        c = float(df["close"].iloc[-1])
        pad = pd.DataFrame({"ts": [int(last)], "open": [c], "high": [c], "low": [c], "close": [c], "volume": [0.0]})
        df = pd.concat([df, pad], ignore_index=True)
    return _standard(df), record


# ----------------------------------------------------------------------------- the verdict and the description


def criteria(base: Mapping[str, Any], dear: Mapping[str, Any], bh: Mapping[str, Any], split_equity: float) -> dict[str, bool]:
    """Spec 5.3's six criteria: ``base`` and ``dear`` are the metrics of the run with the base costs and with fee and
    slippage x 1.5, ``bh`` buy & hold's, ``split_equity`` the base run's equity at 2026-09-21 00:00 UTC."""
    c = {
        "c1_return_gt_0": bool(base["total_return"] > 0),
        "c2_max_dd_le_30pct": bool(base["max_dd"] <= MAX_DD),
        "c3_sharpe_gt_buy_hold": bool(base["sharpe"] > bh["sharpe"]),
        "c4_calmar_gt_buy_hold": bool(base["calmar"] > bh["calmar"]),
        "c5_return_gt_0_costs_x1_5": bool(dear["total_return"] > 0),
        "c6_equity_at_split_gt_start": bool(split_equity > INITIAL_EQUITY),
    }
    c["passed"] = all(c.values())
    return c


def describe(base: SimResult, filled: pd.DataFrame) -> dict[str, Any]:
    """Information only (spec 5.3): the window 2026-09-21 00:00 .. 2026-11-22 00:00 UTC and the whole run by side and year."""
    eq = {p.ts: p.equity for p in base.equity}
    close = dict(zip(filled["ts"].to_numpy(dtype=np.int64).tolist(), filled["close"].to_numpy(dtype=np.float64).tolist()))
    w0, w1 = SPLIT_TS - H1, WINDOW_END_TS - H1  # the last closes before the window and inside it
    in_window = [t for t in base.trades if SPLIT_TS <= t.entry_ts < WINDOW_END_TS]
    by_year: dict[str, int] = {}
    for ts in base.entry_ts:
        year = str(datetime.fromtimestamp(ts, UTC).year)
        by_year[year] = by_year.get(year, 0) + 1
    return {
        "window": {
            "start_ts": SPLIT_TS,
            "end_ts": WINDOW_END_TS,
            "strategy_return": eq[w1] / eq[w0] - 1.0,
            "price_change": close[w1] / close[w0] - 1.0,
            "entries": {"long": sum(1 for t in in_window if t.direction == 1),
                        "short": sum(1 for t in in_window if t.direction == -1)},
        },
        "sides": sides(base.trades),
        "entries_by_year": by_year,
        "fees": float(sum(t.fees for t in base.trades)),
        "funding": float(sum(t.funding for t in base.trades)),
        "skipped_orders": base.skipped,
        "halted_ts": base.halted_ts,
    }


# ----------------------------------------------------------------------------- the one run


def _code_changes(lock: Mapping[str, Any]) -> list[str]:
    now = {**{f"gtrend/{k}": v for k, v in gtrend_hashes().items()}, **a_module_hashes()}
    then = {**{f"gtrend/{k}": v for k, v in lock["code"].items()}, **lock["a_modules"]}
    return sorted(k for k in set(now) | set(then) if now.get(k) != then.get(k))


def run_holdout(
    pre2024: pd.DataFrame,
    *,
    confirm: bool,
    cache_dir: Path,
    count_path: Path,
    walkforward_path: Path,
    lock_path: Path = LOCK_PATH,
    retry: bool = False,
    fetch: Fetch = fetch_1h,
    commit: Commit = commit_lock,
) -> dict[str, Any]:
    """The one-shot holdout over [2024-01-01, last_bar_ts]; returns the lock with its first_run. ``pre2024``: the cached bars
    before 2024-01-01 (data.load_btc_1h)."""
    if not confirm:
        raise HoldoutGError("the holdout is single-use: pass confirm=True (CLI: --confirm) after the user's approval")
    path = Path(lock_path)
    lock = committed_lock(path)
    if path.read_text(encoding="utf-8") != committed_text(path):
        raise HoldoutGError(f"{path} has uncommitted changes: inspect it by hand before anything runs")
    if lock.get("first_run") is not None:
        raise HoldoutGError("the holdout has already run once: no rerun (spec 5.3)")
    attempts = lock.get("attempts") or []
    if attempts and not retry:
        raise HoldoutGError("the lock records an attempt: it does not run again. Only an attempt that produced no result at "
                            "all may be retried, after the user's approval (CLI: --retry-after-technical-failure)")
    if retry and not attempts:
        raise HoldoutGError("there is no failed attempt to retry")
    changed = _code_changes(lock)
    if changed:
        raise HoldoutGError(f"{changed} changed after the lock: refusing")
    for label, report, key in (("stage-1", Path(count_path), "count_sha256"), ("stage-2", Path(walkforward_path), "walkforward_sha256")):
        if not report.is_file() or file_sha256(report) != lock[key]:
            raise HoldoutGError(f"the {label} report {report} is not the one the lock records ({key}): refusing before any fetch")
        read_committed(report, label, "", HoldoutGError)  # also committed in HEAD, byte for byte
    refuse_dirty(path)
    refuse_2024(pre2024)
    if bars_sha256(pre2024) != lock["pre2024"]["sha256"]:
        raise HoldoutGError("the cached bars before 2024 are not the ones the lock records")
    last = int(lock["last_bar_ts"])
    fetch_holdout_bars(cache_dir, lock_path=path, fetch=fetch)
    df, record = holdout_frame(pre2024, load_holdout_bars(cache_dir, unlock_holdout_g=True, lock_path=path), last)
    if record["missing_hours"] > HOLDOUT_MAX_MISSING_HOURS:
        raise HoldoutGError(f"the fetched bars miss {record['missing_hours']} hours, the limit is "
                            f"{HOLDOUT_MAX_MISSING_HOURS}: not run, no attempt recorded - report to the user")
    if any(a.get("data", {}).get("sha256") != record["sha256"] for a in attempts):
        raise HoldoutGError("the earlier attempt saw other bars: refusing (inspect by hand)")
    attempt: dict[str, Any] = {"started": _now(), "data": record}
    lock["attempts"] = [*attempts, attempt]
    write_json(path, lock)
    commit(path, "chore(gtrend): record the holdout attempt, before the run")

    n = int(lock["n"])
    base = simulate(df, n, COSTS, RISK, INITIAL_EQUITY, halt_dd=MAX_DD, start_ts=HOLDOUT_START)
    dear = simulate(df, n, scaled_costs(COST_MULT), RISK, INITIAL_EQUITY, halt_dd=MAX_DD, start_ts=HOLDOUT_START)
    filled = fill_gaps(df)
    bh_equity, bh_trades = buy_hold(filled, HOLDOUT_START, last + H1, COSTS, INITIAL_EQUITY)
    m_base = dataclasses.asdict(compute_metrics(base.equity, base.trades))
    m_dear = dataclasses.asdict(compute_metrics(dear.equity, dear.trades))
    m_bh = dataclasses.asdict(compute_metrics(bh_equity, bh_trades))
    split_equity = next(p.equity for p in base.equity if p.ts == SPLIT_TS - H1)
    verdict = criteria(m_base, m_dear, m_bh, split_equity)
    attempt["completed"] = _now()
    lock["first_run"] = {
        "started": attempt["started"],
        "completed": attempt["completed"],
        "start_ts": HOLDOUT_START,
        "end_ts": last + H1,
        "last_bar_ts": last,
        "data": record,
        "n": n,
        "base": m_base,
        "costs_x1_5": m_dear,
        "buy_hold": m_bh,
        "split_equity": float(split_equity),
        "criteria": verdict,
        "passed": verdict["passed"],
        "info": describe(base, filled),
    }
    write_json(path, lock)
    commit(path, "chore(gtrend): record the holdout run")
    return lock


def result_lines(lock: Mapping[str, Any]) -> list[str]:
    fr = lock["first_run"]
    lines = [f"strategy G holdout, N={fr['n']}, 2024-01-01 .. last bar {fr['last_bar_ts']} "
             f"({fr['data']['rows']} hours, {fr['data']['missing_hours']} missing)"]
    for name, key in (("base costs", "base"), ("costs x 1.5", "costs_x1_5"), ("buy & hold", "buy_hold")):
        m = fr[key]
        lines.append(f"{name}: return {m['total_return']:+.2%}, max dd {m['max_dd']:.2%}, Sharpe {m['sharpe']:.2f}, "
                     f"Calmar {m['calmar']:.2f}, {m['n_trades']} trades")
    lines.append(f"equity at 2026-09-21 00:00 UTC: {fr['split_equity']:.2f}")
    lines += [f"{'ok  ' if ok else 'FAIL'} {name}" for name, ok in fr["criteria"].items() if name != "passed"]
    w = fr["info"]["window"]
    lines.append(f"information only - 2026-09-21 .. 2026-11-21: strategy {w['strategy_return']:+.2%}, price "
                 f"{w['price_change']:+.2%}, entries long {w['entries']['long']} short {w['entries']['short']}")
    lines.append(f"holdout {'PASSED' if fr['passed'] else 'FAILED - strategy G ends (spec 5)'}")
    return lines
