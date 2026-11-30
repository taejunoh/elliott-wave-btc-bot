"""Stage 1 of strategy G (Plan 9 spec 5.1): how many entries, and nothing else.

Every candidate runs once through the engine over [2017-01-01, 2024-01-01), with no loss limit and on COUNT_EQUITY, so that no
order can size to 0 contracts: one position at a time, and stops and flips depend on the path, so counting signals would be
wrong. A worker reads the entry times of the run and returns counts by UTC year. It never reads a trade or the equity curve,
and this module refers to no performance code.

The gate: a median over the 4 candidates of at least 84 entries, which is 1.0 per month, proceeds to stage 2. Otherwise
strategy G ends. A candidate below 84 entries is left out of stage 2 even when the gate passes. The window, the candidates
and the bar are constants, not options.

The report also records the sha256 of config.py, rules.py and engine.py: they are frozen from this run on (spec 3).

Run it through `ewbot gtrend count`: the workers are spawned, which needs the main guard of that entry point."""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import statistics
import sys
from collections.abc import Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from ewbot.gtrend.config import CANDIDATES, COUNT_EQUITY, GATE_MEDIAN_ENTRIES, MAX_MISSING_HOURS, MONTHS, exit_bars
from ewbot.gtrend.data import bars_sha256, coverage, refuse_2024
from ewbot.gtrend.engine import simulate

REPORT_KIND = "ewbot-gtrend-count"
FROZEN_FILES = ("config.py", "rules.py", "engine.py")
PROCEED = "PROCEED"
STOP = "STOP"
_NEXT = {
    PROCEED: "next: report to the user; stage 2 needs the user's approval",
    STOP: "spec 5: strategy G ends here; no walk-forward, no other variant",
}

ByYear = dict[int, int]

_WORKER: dict[str, Any] = {}  # per-process, set by the pool initializer


def frozen_hashes() -> dict[str, str]:
    """{file name: sha256 of its bytes} for the three files that are frozen once stage 1 has run."""
    here = Path(__file__).resolve().parent
    return {name: hashlib.sha256((here / name).read_bytes()).hexdigest() for name in FROZEN_FILES}


def tally_entries(entry_ts: Iterable[int]) -> ByYear:
    """{UTC year of the entry: entries}."""
    out: ByYear = {}
    for ts in entry_ts:
        year = datetime.fromtimestamp(ts, UTC).year
        out[year] = out.get(year, 0) + 1
    return out


def _setup_worker(df1h: pd.DataFrame) -> None:
    _WORKER["df1h"] = df1h


def _count_candidate(n: int) -> tuple[int, ByYear]:
    """One engine run of one candidate. Returns the counts and nothing else."""
    return n, tally_entries(simulate(_WORKER["df1h"], n, equity0=COUNT_EQUITY).entry_ts)


def run_count(df1h: pd.DataFrame, workers: int = 1) -> dict[int, ByYear]:
    """Every candidate once, in order. Refuses bars from 2024 on before any run. A worker that fails raises here."""
    refuse_2024(df1h)
    out: dict[int, ByYear] = {}
    if workers <= 1:
        _setup_worker(df1h)
        for n in CANDIDATES:
            out[n] = _count_candidate(n)[1]
            print(f"[count] N={n} done", file=sys.stderr, flush=True)
    else:
        with ProcessPoolExecutor(
            max_workers=min(workers, len(CANDIDATES)),
            mp_context=mp.get_context("spawn"),
            initializer=_setup_worker,
            initargs=(df1h,),
        ) as pool:
            for n, by_year in pool.map(_count_candidate, CANDIDATES):
                out[n] = by_year
                print(f"[count] N={n} done", file=sys.stderr, flush=True)
    return out


def decide(totals: Mapping[int, int]) -> dict[str, Any]:
    """Spec 5.1 on each candidate's entries over the window: the gate, and the candidates that reach stage 2."""
    if set(totals) != set(CANDIDATES):
        raise ValueError(f"the gate needs the candidates {CANDIDATES}, got {sorted(totals)}")
    median = statistics.median(totals.values())
    passed = median >= GATE_MEDIAN_ENTRIES
    return {
        "threshold_entries": GATE_MEDIAN_ENTRIES,
        "threshold_monthly": GATE_MEDIAN_ENTRIES / MONTHS,
        "median_entries": median,
        "median_monthly": median / MONTHS,
        "passed": passed,
        "verdict": PROCEED if passed else STOP,
        "stage2_candidates": [n for n in CANDIDATES if totals[n] >= GATE_MEDIAN_ENTRIES] if passed else [],
    }


def build_report(results: Mapping[int, ByYear], df1h: pd.DataFrame) -> dict[str, Any]:
    totals = {n: sum(by_year.values()) for n, by_year in results.items()}
    cov = coverage(df1h["ts"].to_numpy())
    return {
        "kind": REPORT_KIND,
        "window": {"start": "2017-01-01", "end": "2024-01-01", "months": MONTHS},
        "data": {"first_ts": cov.first_ts, "last_ts": cov.last_ts, "rows": cov.rows, "missing_hours": cov.missing_hours,
                 "max_missing_hours": MAX_MISSING_HOURS, "sha256": bars_sha256(df1h)},
        "code": frozen_hashes(),
        "capital": COUNT_EQUITY,
        "candidates": [
            {
                "n": n,
                "exit_bars": exit_bars(n),
                "entries": totals[n],
                "monthly": totals[n] / MONTHS,
                "by_year": {str(y): by_year[y] for y in sorted(by_year)},
            }
            for n, by_year in results.items()
        ],
        **decide(totals),
    }


def report_lines(rep: Mapping[str, Any]) -> list[str]:
    win, data = rep["window"], rep["data"]
    lines = [
        f"strategy G entries, {win['start']} .. {win['end']} (end exclusive), {win['months']} months",
        f"cache: {data['rows']} hours, {data['missing_hours']} missing (limit {data['max_missing_hours']}), "
        f"sha256 {data['sha256'][:12]}",
    ]
    for row in rep["candidates"]:
        lines.append(f"N={row['n']} exit={row['exit_bars']}: {row['entries']} entries, {row['monthly']:.2f} per month")
    lines.append(f"median of {len(rep['candidates'])} candidates = {rep['median_entries']} entries = "
                 f"{rep['median_monthly']:.3f} per month (needs >= {rep['threshold_entries']} entries)")
    lines.append(f"verdict: {rep['verdict']}")
    if rep["verdict"] == PROCEED:
        lines.append("stage 2 candidates (>= {} entries): {}".format(
            rep["threshold_entries"], ", ".join(f"N={n}" for n in rep["stage2_candidates"])))
    lines.append("frozen from now on: " + ", ".join(f"{name} {digest[:12]}" for name, digest in rep["code"].items()))
    lines.append(_NEXT[rep["verdict"]])
    return lines
