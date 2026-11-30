"""Stage 3 on synthetic data only: seeded random-walk bars, hand-made reports, a throw-away git repository and a fake
fetcher. No test uses the network, the real data/cache or the real holdout-g.lock."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from ewbot.gtrend import holdout
from ewbot.gtrend.config import (
    COSTS,
    HOLDOUT_MAX_MISSING_HOURS,
    HOLDOUT_START,
    INITIAL_EQUITY,
    MIN_LAST_BAR_TS,
    REPLAY_ANCHOR,
    SPLIT_TS,
    WINDOW_END_TS,
)
from ewbot.gtrend.count import PROCEED
from ewbot.gtrend.data import LOCK_BOUND, DataWindowError, LockError, bars_sha256, cache_file, lock_digest, lock_valid
from ewbot.gtrend.engine import EquityPoint, SimResult, Trade
from ewbot.gtrend.holdout import HoldoutGError, create_lock, criteria, g_cache_file, holdout_frame, run_holdout
from ewbot.gtrend.research import ResearchError, conditions
from tests.gtrend.helpers import H, commit_reports, count_report, random_walk

LAST = MIN_LAST_BAR_TS + 5 * H  # the lock's last bar in these tests: 2026-11-22 04:00 UTC
NOW = LAST + H + 7  # a lock written at this instant has that last bar
PRE = random_walk(REPLAY_ANCHOR - 30 * 24 * H, HOLDOUT_START)  # the "cached bars before 2024" of these tests
POST = random_walk(HOLDOUT_START, LAST + 50 * H, seed=11, price=float(PRE["close"].iloc[-1]))  # runs past the last bar


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return r.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository with one commit, a reports folder and both stage reports (committed with -f), stage 2 passed with N = 40."""
    root = tmp_path / "repo"
    (root / "reports").mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    (root / "README.md").write_text("x\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "init")
    count_path = root / "reports" / "gtrend-count.json"
    count_path.write_text(json.dumps(count_report(PRE), indent=1), encoding="utf-8")
    (root / "reports" / "gtrend-walkforward.json").write_text(
        json.dumps(walkforward_report(count_path), indent=1), encoding="utf-8")
    commit_reports(root, count_path, root / "reports" / "gtrend-walkforward.json")  # stages 2 and 3 take committed reports only
    return root


def walkforward_report(count_path: Path) -> dict:
    """A hand-made stage-2 report that passed with N = 40, bound to the stage-1 report at ``count_path``."""
    rep = json.loads(count_path.read_text(encoding="utf-8"))
    oos = {"total_return": 0.5, "max_dd": 0.2, "sharpe": 1.2, "calmar": 0.9, "n_trades": 100}
    bh = {"total_return": 10.0, "max_dd": 0.77, "sharpe": 1.1, "calmar": 0.8, "n_trades": 1}
    cond = conditions(oos, bh, 9, 10)
    return {"kind": "ewbot-gtrend-walkforward", "count_sha256": holdout.file_sha256(count_path), "code": rep["code"],
            "gtrend_code": holdout.gtrend_hashes(), "data_sha256": rep["data"]["sha256"], "candidates": [20, 40, 55, 100], "folds": [{}] * 9 + [{"chosen": 40}], "oos": oos,
            "buy_hold": bh, "final": 40, "final_from_fold": 9, "conditions": cond, "verdict": PROCEED}


def paths(root: Path) -> dict:
    return {"count_path": root / "reports" / "gtrend-count.json",
            "walkforward_path": root / "reports" / "gtrend-walkforward.json", "lock_path": root / "holdout-g.lock"}


def put_walkforward(root: Path, rep: dict) -> None:
    """Rewrite the stage-2 report and commit it: stage 3 takes only a report that is committed as it is on disk."""
    wf = root / "reports" / "gtrend-walkforward.json"
    wf.write_text(json.dumps(rep), encoding="utf-8")
    if git(root, "status", "--porcelain", "--", str(wf)).strip():
        commit_reports(root, wf)


def locked(root: Path) -> Path:
    """Write the lock and commit it; returns its path."""
    create_lock(PRE, now_ts=NOW, **paths(root))
    git(root, "add", "holdout-g.lock")
    git(root, "commit", "-q", "-m", "lock")
    return root / "holdout-g.lock"


class FakeFetch:
    """A's fetch_1h signature over the synthetic bars; records every window it was asked for."""

    def __init__(self, bars: pd.DataFrame = POST) -> None:
        self.bars = bars
        self.calls: list[tuple[str, int, int]] = []

    def __call__(self, product: str, start_ts: int, end_ts: int) -> pd.DataFrame:
        self.calls.append((product, start_ts, end_ts))
        return self.bars[(self.bars["ts"] >= start_ts) & (self.bars["ts"] < end_ts)].reset_index(drop=True)


def run(root: Path, **kw) -> dict:
    kw.setdefault("fetch", FakeFetch())
    kw.setdefault("count_path", root / "reports" / "gtrend-count.json")
    kw.setdefault("walkforward_path", root / "reports" / "gtrend-walkforward.json")
    return run_holdout(PRE, confirm=True, cache_dir=root / "cache", lock_path=root / "holdout-g.lock", **kw)


# ----------------------------------------------------------------------------- the lock


def test_the_lock_fixes_the_candidate_the_values_the_code_the_bars_the_reports_and_the_instants(repo):
    lock = create_lock(PRE, now_ts=NOW, **paths(repo))
    assert lock_valid(repo / "holdout-g.lock") and json.loads((repo / "holdout-g.lock").read_text()) == lock
    assert (lock["kind"], lock["version"], lock["product"], lock["n"]) == ("ewbot-gtrend-holdout", 1, "BTC-USD", 40)
    cfg = lock["config"]
    assert (cfg["n"], cfg["exit_bars"], cfg["bar_seconds"], cfg["atr_bars"], cfg["atr_stop_mult"]) == (40, 20, 14_400, 20, 2.0)
    assert (cfg["risk"]["risk_pct"], cfg["risk"]["max_leverage"], cfg["initial_equity"], cfg["max_dd"]) == (0.02, 3.0, 10_000.0, 0.30)
    assert (cfg["costs"]["fee_rate"], cfg["costs"]["slippage"], cfg["costs"]["funding_apr_long"]) == (0.00114, 0.0005, 0.10)
    assert cfg["costs_scaled"]["fee_rate"] == pytest.approx(0.00171) and cfg["costs_scaled"]["slippage"] == pytest.approx(0.00075)
    assert (cfg["cost_mult"], cfg["short_funding"], cfg["holdout_max_missing_hours"]) == (1.5, 0.0, 125)
    assert lock["code"] == holdout.gtrend_hashes() and set(lock["code"]) >= {"config.py", "rules.py", "engine.py", "holdout.py"}
    assert lock["a_modules"] == holdout.a_module_hashes() and "data/candles.py" in lock["a_modules"]
    assert lock["pre2024"]["sha256"] == bars_sha256(PRE) and lock["pre2024"]["rows"] == len(PRE)
    assert lock["count_sha256"] == holdout.file_sha256(paths(repo)["count_path"])
    assert lock["walkforward_sha256"] == holdout.file_sha256(paths(repo)["walkforward_path"])
    assert (lock["holdout_start"], lock["replay_anchor"], lock["last_bar_ts"]) == (HOLDOUT_START, REPLAY_ANCHOR, LAST)
    assert (lock["split_ts"], lock["window_end_ts"]) == (SPLIT_TS, WINDOW_END_TS)
    assert len(lock["criteria"]) == 6
    assert lock["sha256"] == lock_digest(lock) and set(LOCK_BOUND) <= set(lock)
    assert lock["attempts"] == [] and lock["first_run"] is None


def test_the_last_bar_is_the_last_complete_hour_of_the_clock_and_not_before_2026_11_21_23_utc(repo):
    with pytest.raises(HoldoutGError, match="2026-11-21 23:00"):
        create_lock(PRE, now_ts=MIN_LAST_BAR_TS + H - 1, **paths(repo))  # the 23:00 bar is not complete yet
    assert not (repo / "holdout-g.lock").exists()
    assert create_lock(PRE, now_ts=MIN_LAST_BAR_TS + H, **paths(repo))["last_bar_ts"] == MIN_LAST_BAR_TS


def test_the_lock_is_written_once_and_only_on_a_clean_tree(repo):
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    with pytest.raises(HoldoutGError, match="uncommitted changes"):
        create_lock(PRE, now_ts=NOW, **paths(repo))
    git(repo, "checkout", "--", "README.md")
    create_lock(PRE, now_ts=NOW, **paths(repo))
    with pytest.raises(HoldoutGError, match="written once"):
        create_lock(PRE, now_ts=NOW, **paths(repo))


def test_a_lock_that_was_ever_committed_cannot_be_written_again_even_after_it_is_deleted(repo):
    lock_path = locked(repo)
    run(repo)  # lock committed, holdout run on it
    lock_path.unlink()  # deleted, the deletion not committed: HEAD still holds the lock
    with pytest.raises(HoldoutGError, match="already written once"):
        create_lock(PRE, now_ts=NOW + 10 * H, **paths(repo))
    assert not lock_path.exists()
    git(repo, "add", "-A", ".")
    git(repo, "commit", "-q", "-m", "delete the lock")  # the deletion committed: only the history still holds it
    assert git(repo, "status", "--porcelain", "--untracked-files=no").strip() == ""
    with pytest.raises(HoldoutGError, match="already written once"):
        create_lock(PRE, now_ts=NOW + 10 * H, **paths(repo))
    assert not lock_path.exists()


def test_the_lock_needs_a_stage_2_that_ran_on_the_gtrend_code_the_lock_records(repo):
    p = paths(repo)
    good = json.loads(p["walkforward_path"].read_text())
    assert good["gtrend_code"] == holdout.gtrend_hashes()  # the fixture's report: every gtrend file, as of now
    for other in ({**good["gtrend_code"], "research.py": "0" * 64}, {k: v for k, v in good["gtrend_code"].items() if k != "holdout.py"},
                  {**good["gtrend_code"], "extra.py": "0" * 64}, good["code"], None, []):
        bad = {**good, "gtrend_code": other}
        put_walkforward(repo, bad)
        with pytest.raises(HoldoutGError, match="other gtrend code"):
            create_lock(PRE, now_ts=NOW, **p)
        assert not p["lock_path"].exists()
    del good["gtrend_code"]
    put_walkforward(repo, good)
    with pytest.raises(HoldoutGError, match="other gtrend code"):
        create_lock(PRE, now_ts=NOW, **p)
    assert not p["lock_path"].exists()


def test_a_source_file_edited_after_stage_2_cannot_be_locked(repo, monkeypatch):
    p = paths(repo)
    now = holdout.gtrend_hashes()
    monkeypatch.setattr(holdout, "gtrend_hashes", lambda: {**now, "research.py": "0" * 64})
    with pytest.raises(HoldoutGError, match="other gtrend code"):
        create_lock(PRE, now_ts=NOW, **p)
    assert not p["lock_path"].exists()


def test_the_lock_needs_the_strategy_a_modules_of_the_stage_1_report(repo, monkeypatch):
    now = holdout.a_module_hashes()
    monkeypatch.setattr("ewbot.gtrend.research.a_module_hashes", lambda: {**now, "risk/sizing.py": "0" * 64})
    with pytest.raises(ResearchError, match=r"risk/sizing\.py"):
        create_lock(PRE, now_ts=NOW, **paths(repo))
    assert not (repo / "holdout-g.lock").exists()


def test_ever_committed_also_looks_inside_a_folder_that_is_gone(repo):
    reports = repo / "reports"
    assert not holdout.ever_committed(repo / "reports" / "gone" / "r.json")
    (reports / "gone").mkdir()
    (reports / "gone" / "r.json").write_text("{}", encoding="utf-8")
    git(repo, "add", "-f", "reports/gone/r.json")
    git(repo, "commit", "-q", "-m", "r")
    assert holdout.ever_committed(repo / "reports" / "gone" / "r.json")
    git(repo, "rm", "-q", "-r", "reports/gone")
    git(repo, "commit", "-q", "-m", "gone")
    assert not (reports / "gone").exists()
    assert holdout.ever_committed(repo / "reports" / "gone" / "r.json")  # the folder is gone, the history holds the file
    assert not holdout.ever_committed(repo / "reports" / "gone" / "other.json")


def test_the_lock_needs_a_stage_2_that_passed_on_this_stage_1_report_and_these_bars(repo, monkeypatch):
    p = paths(repo)
    good = json.loads(p["walkforward_path"].read_text())

    def refused(rep: dict, exc: type, match: str) -> None:
        put_walkforward(repo, rep)
        with pytest.raises(exc, match=match):
            create_lock(PRE, now_ts=NOW, **p)
        assert not p["lock_path"].exists()

    failed = copy.deepcopy(good)
    failed["oos"]["total_return"] = -0.1
    refused(failed, ResearchError, "does not follow")
    failed["conditions"], failed["verdict"] = conditions(failed["oos"], failed["buy_hold"], 9, 10), "STOP"
    refused(failed, ResearchError, "did not pass")
    refused({**good, "count_sha256": "0" * 64}, HoldoutGError, "not run on this stage-1 report")
    refused({**good, "data_sha256": "0" * 64}, HoldoutGError, "not the ones stages 1 and 2 ran on")
    put_walkforward(repo, good)
    with pytest.raises(HoldoutGError, match="not the ones stages 1 and 2 ran on"):
        create_lock(PRE.iloc[1:], now_ts=NOW, **p)
    with pytest.raises(DataWindowError, match="2024"):
        create_lock(pd.concat([PRE, POST.iloc[:1]]), now_ts=NOW, **p)
    p["walkforward_path"].unlink()
    with pytest.raises(HoldoutGError, match="comes first"):
        create_lock(PRE, now_ts=NOW, **p)
    put_walkforward(repo, good)
    monkeypatch.setattr("ewbot.gtrend.research.frozen_hashes", lambda: {**good["code"], "engine.py": "0" * 64})
    with pytest.raises(ResearchError, match="engine"):
        create_lock(PRE, now_ts=NOW, **p)
    assert not p["lock_path"].exists()


# ----------------------------------------------------------------------------- strategy G's bars from 2024 on


def test_nothing_is_fetched_or_read_without_a_valid_committed_lock(repo):
    fetch = FakeFetch()
    cache = repo / "cache"
    for text in (None, "{}", json.dumps({"kind": "ewbot-gtrend-holdout", "sha256": "0" * 64})):  # missing, a name, a shape
        if text is not None:
            (repo / "holdout-g.lock").write_text(text, encoding="utf-8")
        with pytest.raises(LockError, match="not a valid strategy-G lock"):
            holdout.fetch_holdout_bars(cache, lock_path=repo / "holdout-g.lock", fetch=fetch)
        with pytest.raises(LockError, match="not a valid strategy-G lock"):
            holdout.load_holdout_bars(cache, unlock_holdout_g=True, lock_path=repo / "holdout-g.lock")
    (repo / "holdout-g.lock").unlink()
    create_lock(PRE, now_ts=NOW, **paths(repo))  # valid, but not committed yet
    with pytest.raises(HoldoutGError, match="not committed as written"):
        holdout.fetch_holdout_bars(cache, lock_path=repo / "holdout-g.lock", fetch=fetch)
    with pytest.raises(HoldoutGError, match="not committed as written"):
        holdout.load_holdout_bars(cache, unlock_holdout_g=True, lock_path=repo / "holdout-g.lock")
    assert fetch.calls == [] and not cache.exists()


def test_the_fetch_fills_strategy_g_s_own_file_up_to_the_last_bar_and_never_a_s_cache(repo):
    lock_path = locked(repo)
    fetch = FakeFetch()
    path = holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=fetch)
    assert path == g_cache_file(repo / "cache") == repo / "cache" / "BTC-USD_1h_g.parquet"
    assert [p.name for p in (repo / "cache").iterdir()] == ["BTC-USD_1h_g.parquet"] and not cache_file(repo / "cache").exists()
    stored = pd.read_parquet(path)
    assert (stored["ts"].iloc[0], stored["ts"].iloc[-1]) == (HOLDOUT_START, LAST)  # POST runs 49 hours further
    assert len(stored) == (LAST - HOLDOUT_START) // H + 1
    assert all(c[0] == "BTC-USD" and HOLDOUT_START <= c[1] < c[2] <= LAST + H for c in fetch.calls)
    assert fetch.calls[0][1] == HOLDOUT_START and fetch.calls[-1][2] == LAST + H
    again = FakeFetch()
    holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=again)
    assert again.calls == []  # complete: nothing more to ask for


def test_an_interrupted_fetch_resumes_after_the_last_saved_bar(repo):
    lock_path = locked(repo)

    class Dies(FakeFetch):
        def __call__(self, product, start_ts, end_ts):
            if self.calls:
                raise RuntimeError("network down")
            return super().__call__(product, start_ts, end_ts)

    with pytest.raises(RuntimeError, match="network down"):
        holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=Dies())
    saved = pd.read_parquet(g_cache_file(repo / "cache"))
    assert len(saved) == holdout.CHUNK_HOURS  # the first chunk was saved
    resume = FakeFetch()
    holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=resume)
    assert resume.calls[0][1] == int(saved["ts"].iloc[-1]) + H
    assert pd.read_parquet(g_cache_file(repo / "cache"))["ts"].iloc[-1] == LAST


def test_reading_the_bars_from_2024_on_needs_the_keyword(repo):
    lock_path = locked(repo)
    holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=FakeFetch())
    with pytest.raises(HoldoutGError, match="unlock_holdout_g=True"):
        holdout.load_holdout_bars(repo / "cache", lock_path=lock_path)
    with pytest.raises(HoldoutGError, match="unlock_holdout_g=True"):
        holdout.load_holdout_bars(repo / "cache", unlock_holdout_g=1, lock_path=lock_path)  # only the literal True
    df = holdout.load_holdout_bars(repo / "cache", unlock_holdout_g=True, lock_path=lock_path)
    assert (df["ts"].iloc[0], df["ts"].iloc[-1]) == (HOLDOUT_START, LAST)


def test_the_holdout_frame_is_the_warm_up_plus_the_fetched_bars_and_counts_the_missing_hours():
    g = POST[POST["ts"] <= LAST]
    df, rec = holdout_frame(PRE, g, LAST)
    assert (df["ts"].iloc[0], df["ts"].iloc[-1]) == (REPLAY_ANCHOR, LAST)  # PRE starts 30 days earlier: cut at the anchor
    assert rec == {"start_ts": HOLDOUT_START, "last_bar_ts": LAST, "rows": len(g), "missing_hours": 0, "sha256": bars_sha256(g)}
    holes = g.drop(index=g.index[[5, 6, 100]])
    assert holdout_frame(PRE, holes, LAST)[1]["missing_hours"] == 3
    short = g.iloc[:-2]  # the last two hours never arrived
    df2, rec2 = holdout_frame(PRE, short, LAST)
    assert rec2["missing_hours"] == 2 and rec2["sha256"] == bars_sha256(short)
    assert df2["ts"].iloc[-1] == LAST and df2["close"].iloc[-1] == short["close"].iloc[-1] and df2["volume"].iloc[-1] == 0.0


# ----------------------------------------------------------------------------- the verdict

M = {"total_return": 0.2, "max_dd": 0.30, "sharpe": 0.6, "calmar": 0.3}
BH = {"total_return": 0.3, "max_dd": 0.56, "sharpe": 0.5, "calmar": 0.2}


def test_all_six_criteria_pass_together():
    assert criteria(M, {"total_return": 0.01}, BH, 10_000.01) == {
        "c1_return_gt_0": True, "c2_max_dd_le_30pct": True, "c3_sharpe_gt_buy_hold": True, "c4_calmar_gt_buy_hold": True,
        "c5_return_gt_0_costs_x1_5": True, "c6_equity_at_split_gt_start": True, "passed": True}


@pytest.mark.parametrize(
    ("base", "dear", "split", "failed"),
    [
        ({**M, "total_return": 0.0}, 0.01, 10_001.0, "c1_return_gt_0"),
        ({**M, "max_dd": 0.3001}, 0.01, 10_001.0, "c2_max_dd_le_30pct"),
        ({**M, "sharpe": 0.5}, 0.01, 10_001.0, "c3_sharpe_gt_buy_hold"),
        ({**M, "calmar": 0.2}, 0.01, 10_001.0, "c4_calmar_gt_buy_hold"),
        (M, 0.0, 10_001.0, "c5_return_gt_0_costs_x1_5"),
        (M, 0.01, 10_000.0, "c6_equity_at_split_gt_start"),  # strictly above the start
    ],
)
def test_each_criterion_fails_alone(base, dear, split, failed):
    c = criteria(base, {"total_return": dear}, BH, split)
    assert c["passed"] is False and [k for k, ok in c.items() if not ok and k != "passed"] == [failed]


def test_the_description_of_the_window_is_computed_from_the_closes_before_and_inside_it():
    w0, w1 = SPLIT_TS - H, WINDOW_END_TS - H
    long_in = Trade(SPLIT_TS, SPLIT_TS + H, 1, 1, 100.0, 101.0, 90.0, 4.0, 1.0, 0.5, "EXIT", 0.1)
    short_in = Trade(WINDOW_END_TS - H, WINDOW_END_TS, -1, 1, 100.0, 99.0, 110.0, 6.0, 2.0, 0.0, "END", 0.1)
    before = Trade(SPLIT_TS - H, SPLIT_TS, -1, 1, 100.0, 99.0, 110.0, -3.0, 0.25, 0.0, "EXIT", 0.1)  # entered before it
    base = SimResult((before.entry_ts, long_in.entry_ts, short_in.entry_ts), (before, long_in, short_in),
                     (EquityPoint(w0, 12_000.0), EquityPoint(w1, 15_000.0)), 3, None)
    filled = pd.DataFrame({"ts": [w0, w1], "close": [80_000.0, 50_000.0]})
    d = holdout.describe(base, filled)
    assert d["window"] == {"start_ts": SPLIT_TS, "end_ts": WINDOW_END_TS, "strategy_return": pytest.approx(0.25),
                           "price_change": pytest.approx(-0.375), "entries": {"long": 1, "short": 1}}
    assert d["sides"] == {"long": {"n": 1, "pnl": 4.0}, "short": {"n": 2, "pnl": 3.0}}
    assert d["entries_by_year"] == {"2026": 3}
    assert (d["fees"], d["funding"], d["skipped_orders"], d["halted_ts"]) == (3.25, 0.5, 3, None)


# ----------------------------------------------------------------------------- the one run


def test_the_holdout_needs_the_confirmation(repo):
    locked(repo)
    with pytest.raises(HoldoutGError, match="confirm=True"):
        run_holdout(PRE, confirm=False, cache_dir=repo / "cache", lock_path=repo / "holdout-g.lock", fetch=FakeFetch(),
                    count_path=paths(repo)["count_path"], walkforward_path=paths(repo)["walkforward_path"])
    assert not (repo / "cache").exists()


def test_the_run_records_the_attempt_and_commits_it_before_anything_is_simulated(repo, monkeypatch):
    lock_path = locked(repo)
    events: list[str] = []
    real_simulate, real_commit = holdout.simulate, holdout.commit_lock

    def spy_simulate(*a, **kw):
        events.append("simulate")
        return real_simulate(*a, **kw)

    def spy_commit(path, message):
        on_disk = json.loads(Path(path).read_text())
        events.append(f"commit attempts={len(on_disk['attempts'])} first_run={on_disk['first_run'] is not None}")
        real_commit(path, message)

    monkeypatch.setattr(holdout, "simulate", spy_simulate)
    out = run(repo, commit=spy_commit)
    assert events == ["commit attempts=1 first_run=False", "simulate", "simulate", "commit attempts=1 first_run=True"]
    assert git(repo, "status", "--porcelain", "--untracked-files=no").strip() == ""  # both records are committed
    assert git(repo, "log", "--format=%s").splitlines()[:2] == [
        "chore(gtrend): record the holdout run", "chore(gtrend): record the holdout attempt, before the run"]
    assert json.loads(lock_path.read_text()) == out and lock_valid(lock_path)
    assert git(repo, "show", "--stat", "--format=", "HEAD").split()[0] == "holdout-g.lock"  # the commit holds the lock only


def test_the_first_run_holds_both_runs_buy_and_hold_the_six_criteria_and_the_description(repo, monkeypatch):
    locked(repo)
    seen: list[dict] = []
    real_simulate = holdout.simulate

    def spy(df, n, costs, risk, equity0, **kw):
        seen.append({"n": n, "fee": costs.fee_rate, "slip": costs.slippage, "funding": costs.funding_apr_long,
                     "equity0": equity0, "first": int(df["ts"].iloc[0]), "last": int(df["ts"].iloc[-1]), **kw})
        return real_simulate(df, n, costs, risk, equity0, **kw)

    monkeypatch.setattr(holdout, "simulate", spy)
    fr = run(repo)["first_run"]
    common = {"n": 40, "funding": 0.10, "equity0": 10_000.0, "first": REPLAY_ANCHOR, "last": LAST, "halt_dd": 0.30,
              "start_ts": HOLDOUT_START}
    assert seen[0] == {**common, "fee": 0.00114, "slip": 0.0005}
    assert seen[1] == {**common, "fee": pytest.approx(0.00171), "slip": pytest.approx(0.00075)}
    assert (fr["n"], fr["start_ts"], fr["end_ts"], fr["last_bar_ts"]) == (40, HOLDOUT_START, LAST + H, LAST)
    g = POST[POST["ts"] <= LAST]
    assert fr["data"] == {"start_ts": HOLDOUT_START, "last_bar_ts": LAST, "rows": len(g), "missing_hours": 0,
                          "sha256": bars_sha256(g)}
    df, _ = holdout_frame(PRE, g, LAST)
    base = real_simulate(df, 40, COSTS, holdout.RISK, INITIAL_EQUITY, halt_dd=0.30, start_ts=HOLDOUT_START)
    assert fr["base"]["n_trades"] == len(base.trades) > 0
    assert fr["base"]["total_return"] == pytest.approx(base.equity[-1].equity / INITIAL_EQUITY - 1.0)
    assert base.equity[0].ts == HOLDOUT_START and base.equity[0].equity == INITIAL_EQUITY  # flat at the first bar
    assert fr["split_equity"] == next(p.equity for p in base.equity if p.ts == SPLIT_TS - H)
    assert fr["buy_hold"]["n_trades"] == 1
    second_open = float(g["open"].iloc[1])
    bh_return = (float(g["close"].iloc[-1]) / second_open) * ((1 - 0.0005) / (1 + 0.0005)) * ((1 - 0.00114) / (1 + 0.00114)) - 1
    assert fr["buy_hold"]["total_return"] == pytest.approx(bh_return)  # A's buy_hold with G's fee and slippage, no funding
    assert fr["criteria"] == criteria(fr["base"], fr["costs_x1_5"], fr["buy_hold"], fr["split_equity"])
    assert fr["passed"] is fr["criteria"]["passed"]
    assert fr["info"]["window"]["start_ts"] == SPLIT_TS and fr["info"]["skipped_orders"] == base.skipped
    assert fr["costs_x1_5"]["total_return"] < fr["base"]["total_return"]  # the same path with dearer fills
    assert any(line.startswith("holdout ") for line in holdout.result_lines({"first_run": fr}))


def test_the_holdout_never_runs_twice(repo):
    locked(repo)
    run(repo)
    with pytest.raises(HoldoutGError, match="already run once"):
        run(repo)
    with pytest.raises(HoldoutGError, match="already run once"):
        run(repo, retry=True)


def test_a_recorded_attempt_blocks_a_second_run_unless_it_is_a_retry_on_the_same_bars(repo, monkeypatch):
    locked(repo)

    def crash(*a, **kw):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(holdout, "simulate", crash)
    with pytest.raises(RuntimeError, match="out of memory"):
        run(repo)
    monkeypatch.undo()
    lock = json.loads((repo / "holdout-g.lock").read_text())
    assert len(lock["attempts"]) == 1 and lock["first_run"] is None
    with pytest.raises(HoldoutGError, match="records an attempt"):
        run(repo)
    other = POST.copy()
    other.loc[other.index[10], "close"] += 1.0
    (repo / "cache" / "BTC-USD_1h_g.parquet").unlink()
    with pytest.raises(HoldoutGError, match="saw other bars"):
        run(repo, retry=True, fetch=FakeFetch(other))
    (repo / "cache" / "BTC-USD_1h_g.parquet").unlink()
    out = run(repo, retry=True)
    assert len(out["attempts"]) == 2 and out["first_run"] is not None


def test_a_retry_needs_a_failed_attempt(repo):
    locked(repo)
    with pytest.raises(HoldoutGError, match="no failed attempt"):
        run(repo, retry=True)


def test_too_many_missing_hours_means_no_attempt_and_no_run(repo, monkeypatch):
    lock_path = locked(repo)
    monkeypatch.setattr(holdout, "simulate", lambda *a, **kw: pytest.fail("a run started"))
    g = POST[POST["ts"] <= LAST]
    drop = g.index[1_000 : 1_000 + HOLDOUT_MAX_MISSING_HOURS + 1]
    with pytest.raises(HoldoutGError, match="miss 126 hours, the limit is 125"):
        run(repo, fetch=FakeFetch(POST.drop(index=drop)))
    assert json.loads(lock_path.read_text())["attempts"] == []
    assert git(repo, "log", "--format=%s").splitlines()[0] == "lock"


def test_the_run_refuses_changed_code_a_dirty_tree_other_bars_and_an_uncommitted_lock(repo, monkeypatch):
    lock_path = locked(repo)
    fetch = FakeFetch()
    with monkeypatch.context() as m:
        m.setattr(holdout, "gtrend_hashes", lambda: {**json.loads(lock_path.read_text())["code"], "engine.py": "0" * 64})
        with pytest.raises(HoldoutGError, match="gtrend/engine.py"):
            run(repo, fetch=fetch)
    with monkeypatch.context() as m:
        m.setattr(holdout, "a_module_hashes", lambda: {**json.loads(lock_path.read_text())["a_modules"], "risk/sizing.py": "0" * 64})
        with pytest.raises(HoldoutGError, match="risk/sizing.py"):
            run(repo, fetch=fetch)
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    with pytest.raises(HoldoutGError, match="uncommitted changes"):
        run(repo, fetch=fetch)
    git(repo, "checkout", "--", "README.md")
    with pytest.raises(HoldoutGError, match="not the ones the lock records"):
        run_holdout(PRE.iloc[1:], confirm=True, cache_dir=repo / "cache", lock_path=lock_path, fetch=fetch,
                    count_path=paths(repo)["count_path"], walkforward_path=paths(repo)["walkforward_path"])
    lock = json.loads(lock_path.read_text())
    lock["attempts"] = [{"started": "by hand"}]
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(HoldoutGError, match="uncommitted changes"):
        run(repo, fetch=fetch)
    assert fetch.calls == [] and not (repo / "cache").exists()  # every refusal came before the first request


def test_the_run_refuses_stage_reports_that_changed_after_the_lock_before_the_first_request(repo):
    locked(repo)
    p = paths(repo)
    for key, name in (("count_path", "stage-1"), ("walkforward_path", "stage-2")):
        fetch = FakeFetch()
        original = p[key].read_text(encoding="utf-8")
        p[key].write_text(original + "\n ", encoding="utf-8")
        with pytest.raises(HoldoutGError, match=f"{name} report"):
            run(repo, fetch=fetch)
        assert fetch.calls == [] and not (repo / "cache").exists()
        p[key].write_text(original, encoding="utf-8")
    assert run(repo)["first_run"] is not None  # restored: runs


# ----------------------------------------------------------------------------- only the committed reports are accepted


@pytest.mark.parametrize("key,name", [("count_path", "stage-1"), ("walkforward_path", "stage-2")])
def test_the_lock_takes_a_report_only_when_it_is_committed_in_head_byte_for_byte(repo, key, name):
    p = paths(repo)
    good = p[key].read_text(encoding="utf-8")
    p[key].write_text(good + "\n ", encoding="utf-8")  # edited, not committed
    with pytest.raises(ResearchError if key == "count_path" else HoldoutGError, match=f"the {name} report.*not byte for byte"):
        create_lock(PRE, now_ts=NOW, **p)
    p[key].write_text(good, encoding="utf-8")
    git(repo, "rm", "-q", "--cached", "--", str(p[key].relative_to(repo)))  # on disk, but not in the index
    git(repo, "commit", "-q", "-m", "untrack the report")
    assert p[key].read_text(encoding="utf-8") == good
    with pytest.raises(ResearchError if key == "count_path" else HoldoutGError, match=f"the {name} report.*not committed in git HEAD"):
        create_lock(PRE, now_ts=NOW, **p)
    assert not p["lock_path"].exists()
    commit_reports(repo, p[key])  # committed again, as it is: accepted
    assert create_lock(PRE, now_ts=NOW, **p)["n"] == 40


@pytest.mark.parametrize("key,name", [("count_path", "stage-1"), ("walkforward_path", "stage-2")])
def test_the_run_takes_a_report_only_when_it_is_committed_in_head_before_the_first_request(repo, key, name):
    locked(repo)
    p = paths(repo)
    fetch = FakeFetch()
    git(repo, "rm", "-q", "--cached", "--", str(p[key].relative_to(repo)))
    git(repo, "commit", "-q", "-m", "untrack the report")  # the file on disk still has the lock's sha256
    with pytest.raises(HoldoutGError, match=f"the {name} report.*not committed in git HEAD"):
        run(repo, fetch=fetch)
    original = p[key].read_text(encoding="utf-8")
    p[key].write_text(original + "\n ", encoding="utf-8")
    commit_reports(repo, p[key])  # HEAD now holds other bytes than the lock records
    p[key].write_text(original, encoding="utf-8")  # the disk has the lock's bytes again
    with pytest.raises(HoldoutGError, match=f"the {name} report.*not byte for byte"):
        run(repo, fetch=fetch)
    assert fetch.calls == [] and not (repo / "cache").exists()
