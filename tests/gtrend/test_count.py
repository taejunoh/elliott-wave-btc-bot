from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import ewbot.gtrend
from ewbot.backtest.runner import utc_ts
from ewbot.gtrend import count
from ewbot.gtrend.config import CANDIDATES, COUNT_EQUITY, END_TS, GATE_MEDIAN_ENTRIES, START_TS
from ewbot.gtrend.data import LAST_TS, DataWindowError, bars_sha256
from tests.gtrend.helpers import T0, B, flip_path

PRICES = {c: 1.0 for c in ("open", "high", "low", "close", "volume")}
FRAME = pd.DataFrame({"ts": pd.Series([START_TS, LAST_TS], dtype="int64"), **PRICES})


def totals(a: int, b: int, c: int, d: int) -> dict[int, int]:
    return dict(zip(CANDIDATES, (a, b, c, d)))


def results(n: int) -> dict[int, count.CandidateCount]:
    return {c: count.CandidateCount({2019: n}, 0) for c in CANDIDATES}


# ----------------------------------------------------------------------------- counting

C = count.CandidateCount
FLIP_COUNTS = {20: C({2017: 2}, 0), 40: C({}, 0), 55: C({}, 0), 100: C({}, 0)}


def test_the_fixed_values():
    assert GATE_MEDIAN_ENTRIES == 84
    assert len(CANDIDATES) == 4
    assert count.FROZEN_FILES == ("config.py", "rules.py", "engine.py")


def test_tally_groups_by_the_utc_year_of_the_entry():
    boundary = utc_ts("2018-01-01")
    assert count.tally_entries([boundary - 3600, boundary, boundary + 3600]) == {2017: 1, 2018: 2}
    assert count.tally_entries([]) == {}


class OnlyEntries:
    """A run result that fails if anything but the entry times is read."""

    entry_ts = (utc_ts("2019-03-01"), utc_ts("2019-04-01"), utc_ts("2021-05-01"))
    skipped = 7  # a count of orders dropped at 0 contracts: not a performance value

    @property
    def equity(self) -> Any:
        raise AssertionError("the count read the equity curve")

    @property
    def trades(self) -> Any:
        raise AssertionError("the count read a trade")


def test_the_worker_returns_counts_by_year_reads_entry_times_only_and_runs_on_the_count_s_capital(monkeypatch):
    seen = {}

    def fake_simulate(df1h, n, **kw):
        seen.update(df=df1h, n=n, kw=kw)
        return OnlyEntries()

    monkeypatch.setattr(count, "simulate", fake_simulate)
    marker = object()
    count._setup_worker(marker)
    assert count._count_candidate(55) == (55, count.CandidateCount({2019: 2, 2021: 1}, 7))
    assert seen == {"df": marker, "n": 55, "kw": {"equity0": COUNT_EQUITY}}
    assert COUNT_EQUITY == 1e60


def test_counts_of_a_hand_computed_path():
    """flip_path has two entries for N = 20 (test_engine has the prices) and is too short for the other candidates."""
    assert count.run_count(flip_path()) == FLIP_COUNTS


def test_two_worker_processes_match_one_process():
    assert count.run_count(flip_path(), workers=2) == count.run_count(flip_path(), workers=1) == FLIP_COUNTS


def test_a_frame_reaching_2024_is_refused_before_any_run(monkeypatch):
    def boom(*a: Any, **kw: Any) -> None:
        raise AssertionError("a run started")

    monkeypatch.setattr(count, "simulate", boom)
    with pytest.raises(DataWindowError, match="2024"):
        count.run_count(pd.DataFrame({"ts": [END_TS]}))


def test_a_failed_worker_raises_and_is_never_counted_as_zero_entries(monkeypatch):
    def fail_on_55(df1h, n, **kw):
        if n == 55:
            raise RuntimeError("worker died")
        return OnlyEntries()

    monkeypatch.setattr(count, "simulate", fail_on_55)
    with pytest.raises(RuntimeError, match="worker died"):
        count.run_count(flip_path())


# ----------------------------------------------------------------------------- the gate


def test_a_median_of_exactly_84_entries_proceeds():
    out = count.decide(totals(84, 84, 84, 84))
    assert out["verdict"] == count.PROCEED and out["passed"] is True
    assert out["median_entries"] == 84 and out["median_monthly"] == 1.0
    assert out["threshold_entries"] == 84 and out["threshold_monthly"] == 1.0
    assert out["stage2_candidates"] == [20, 40, 55, 100]


def test_the_median_of_four_is_the_mean_of_the_middle_two():
    assert count.decide(totals(0, 83, 85, 500))["median_entries"] == 84.0
    assert count.decide(totals(0, 83, 85, 500))["verdict"] == count.PROCEED
    assert count.decide(totals(500, 85, 83, 0))["verdict"] == count.PROCEED  # the order of the candidates does not matter
    assert count.decide(totals(0, 83, 84, 500))["median_entries"] == 83.5
    assert count.decide(totals(0, 83, 84, 500))["verdict"] == count.STOP


def test_one_large_candidate_does_not_carry_the_gate():
    assert count.decide(totals(10, 10, 10, 10_000))["verdict"] == count.STOP


def test_the_gate_takes_the_four_candidates_only():
    with pytest.raises(ValueError, match="candidates"):
        count.decide({20: 500})
    with pytest.raises(ValueError, match="candidates"):
        count.decide({**totals(1, 1, 1, 1), 30: 1})


def test_a_candidate_below_84_entries_is_left_out_of_stage_2_even_when_the_gate_passes():
    assert count.decide(totals(390, 234, 204, 83))["stage2_candidates"] == [20, 40, 55]
    assert count.decide(totals(390, 234, 204, 84))["stage2_candidates"] == [20, 40, 55, 100]
    assert count.decide(totals(390, 100, 68, 50))["stage2_candidates"] == [20, 40]  # median 84: at least two always remain
    assert count.decide(totals(390, 100, 67, 50))["stage2_candidates"] == []  # median 83.5: the gate failed, no stage 2


# ----------------------------------------------------------------------------- the report


def test_the_report_has_per_candidate_counts_the_median_the_verdict_the_measured_hours_and_the_frozen_code():
    res = results(84)
    res[55] = C({2023: 2, 2017: 100}, 3)
    rep = count.build_report(res, FRAME)
    row = next(r for r in rep["candidates"] if r["n"] == 55)
    assert row == {"n": 55, "exit_bars": 27, "entries": 102, "monthly": 102 / 84, "by_year": {"2017": 100, "2023": 2},
                   "skipped": 3}
    assert list(row["by_year"]) == ["2017", "2023"]
    assert [r["n"] for r in rep["candidates"]] == [20, 40, 55, 100]
    assert rep["kind"] == count.REPORT_KIND == "ewbot-gtrend-count"
    assert rep["window"] == {"start": "2017-01-01", "end": "2024-01-01", "months": 84}
    assert rep["data"] == {"first_ts": START_TS, "last_ts": LAST_TS, "rows": 2, "missing_hours": 61_342,
                           "max_missing_hours": 300, "sha256": bars_sha256(FRAME)}
    assert rep["median_entries"] == 84 and rep["verdict"] == count.PROCEED
    assert rep["stage2_candidates"] == [20, 40, 55, 100] and rep["capital"] == 1e60
    json.dumps(rep)


def test_the_report_records_the_sha256_of_the_three_frozen_files():
    pkg = Path(ewbot.gtrend.__file__).resolve().parent
    want = {name: hashlib.sha256((pkg / name).read_bytes()).hexdigest() for name in ("config.py", "rules.py", "engine.py")}
    assert count.frozen_hashes() == want
    assert count.build_report(results(84), FRAME)["code"] == want


def test_the_report_records_the_sha256_of_the_strategy_a_modules_the_engine_depends_on():
    src = Path(ewbot.gtrend.__file__).resolve().parents[1]
    want = {rel: hashlib.sha256((src / rel).read_bytes()).hexdigest() for rel in count.A_MODULES}
    assert count.a_module_hashes() == want and "risk/sizing.py" in want and "data/candles.py" in want
    assert count.build_report(results(84), FRAME)["a_modules"] == want


def test_gtrend_hashes_cover_every_gtrend_source_file():
    pkg = Path(ewbot.gtrend.__file__).resolve().parent
    want = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(pkg.glob("*.py"))}
    assert count.gtrend_hashes() == want
    assert {"config.py", "rules.py", "engine.py", "count.py", "research.py", "holdout.py"} <= set(want)


def test_the_report_counts_the_orders_dropped_at_0_contracts_per_candidate():
    res = results(84)
    res[40] = C({2019: 84}, 5)
    rep = count.build_report(res, FRAME)
    assert {r["n"]: r["skipped"] for r in rep["candidates"]} == {20: 0, 40: 5, 55: 0, 100: 0}


def test_the_printed_lines_show_each_candidate_the_median_the_verdict_and_the_frozen_files():
    rep = count.build_report(results(84), FRAME)
    lines = count.report_lines(rep)
    assert f"cache: 2 hours, 61342 missing (limit 300), sha256 {bars_sha256(FRAME)[:12]}" in lines
    assert "N=20 exit=10: 84 entries, 1.00 per month" in lines
    assert "N=100 exit=50: 84 entries, 1.00 per month" in lines
    assert sum(line.startswith("N=") for line in lines) == 4
    assert "median of 4 candidates = 84.0 entries = 1.000 per month (needs >= 84 entries)" in lines
    assert "verdict: PROCEED" in lines
    assert "stage 2 candidates (>= 84 entries): N=20, N=40, N=55, N=100" in lines
    frozen = next(line for line in lines if line.startswith("frozen from now on: "))
    assert all(f"{name} {digest[:12]}" in frozen for name, digest in rep["code"].items())


def test_a_failed_gate_says_strategy_g_ends():
    lines = count.report_lines(count.build_report(results(83), FRAME))
    assert "verdict: STOP" in lines and any("strategy G ends here" in line for line in lines)
    assert not any(line.startswith("stage 2 candidates") for line in lines)


# ----------------------------------------------------------------------------- no performance value (spec 5.1, 6)

ALLOWED_KEYS = {"kind", "window", "start", "end", "months", "data", "first_ts", "last_ts", "rows", "missing_hours",
                "max_missing_hours", "sha256", "code", "config.py", "rules.py", "engine.py", "capital", "candidates", "n",
                "exit_bars", "entries", "monthly", "by_year", "threshold_entries", "threshold_monthly", "median_entries",
                "median_monthly", "passed", "verdict", "stage2_candidates", "a_modules", "skipped"}
PERFORMANCE_WORDS = re.compile(
    r"\b(pnl|profit|loss|returns?|sharpe|sortino|calmar|drawdown|max_dd|cagr|win_rate|avg_r|r_multiple|equity|exposure|"
    r"exit_reason|funding|fees?)\b", re.I)
PERFORMANCE_MODULES = {"metrics", "report", "benchmarks", "holdout", "walkforward", "research"}
PERFORMANCE_NAMES = {"compute_metrics", "evaluate_criteria", "trade_stats", "bootstrap_ci", "breakdowns", "buy_hold", "folds",
                     "walk_forward"}
RESULT_ATTRS = {"trades", "equity", "pnl", "fees", "funding", "exit_reason", "exit_ts", "exit_price", "entry_price", "contracts",
                "direction", "stop", "cash", "r_multiple", "halted_ts"}  # not "skipped": a count of dropped orders, recorded on purpose


def _performance_refs(tree: ast.AST) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[-1] in PERFORMANCE_MODULES]
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[-1] in PERFORMANCE_MODULES:
                found.append(str(node.module))
            found += [a.name for a in node.names if a.name in PERFORMANCE_MODULES | PERFORMANCE_NAMES]
        elif isinstance(node, ast.Attribute) and node.attr in RESULT_ATTRS | PERFORMANCE_NAMES:
            found.append(node.attr)
        elif isinstance(node, ast.Name) and node.id in PERFORMANCE_NAMES:
            found.append(node.id)
    return found


@pytest.mark.parametrize(
    "src",
    [
        "import ewbot.backtest.metrics",
        "from ewbot.backtest.metrics import compute_metrics",
        "from ewbot.backtest import metrics",
        "from ewbot.gtrend import research",
        "compute_metrics(a, b)",
        "t.pnl",
        "res.equity",
        "res.trades",
    ],
)
def test_the_performance_guard_catches(src):
    assert _performance_refs(ast.parse(src))


def test_count_py_refers_to_no_performance_code_and_no_trade_result():
    assert _performance_refs(ast.parse(Path(count.__file__).read_text(encoding="utf-8"))) == []


def test_importing_the_count_loads_no_performance_wave_or_strategy_code():
    code = ("import sys, ewbot.gtrend.count\n"
            "bad = ('ewbot.backtest', 'ewbot.waves', 'ewbot.strategy', 'ewbot.engine', 'ewbot.paper', 'ewbot.live',\n"
            "       'ewbot.stratb', 'ewbot.paperb', 'ewbot.aeth', 'ewbot.execution.paper', 'ewbot.gtrend.research',\n"
            "       'ewbot.gtrend.holdout')\n"
            "print(sorted(m for m in sys.modules if m.startswith(bad)), 'ewbot.gtrend.engine' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[] True"  # True: the guard looked at a process that did load the engine


def _keys(o: Any) -> set[str]:
    if isinstance(o, dict):
        return set(o) | {k for v in o.values() for k in _keys(v)}
    if isinstance(o, (list, tuple)):
        return {k for v in o for k in _keys(v)}
    return set()


@pytest.mark.parametrize("n", [84, 83], ids=["proceed", "stop"])
def test_the_report_and_the_printed_lines_hold_no_performance_value(n):
    rep = count.build_report(results(n), FRAME)
    years = {k for k in _keys(rep) if re.fullmatch(r"\d{4}", k)}
    assert years and _keys(rep) - years - set(count.A_MODULES) <= ALLOWED_KEYS  # the A modules' paths are keys of a_modules
    assert not PERFORMANCE_WORDS.search(json.dumps(rep))
    assert not PERFORMANCE_WORDS.search("\n".join(count.report_lines(rep)))


def test_the_word_guard_catches():
    assert PERFORMANCE_WORDS.search('{"sharpe": 1.0}') and PERFORMANCE_WORDS.search("equity 10000")


def test_a_real_run_s_report_holds_no_performance_value():
    df = flip_path()
    rep = count.build_report(count.run_count(df), df)
    assert rep["candidates"][0]["entries"] == 2  # non-vacuity: a run with entries
    assert [r["skipped"] for r in rep["candidates"]] == [0, 0, 0, 0]
    assert not PERFORMANCE_WORDS.search(json.dumps(rep))
    assert df["ts"].iloc[0] == T0 and df["ts"].iloc[-1] == T0 + 27 * B - 3600
