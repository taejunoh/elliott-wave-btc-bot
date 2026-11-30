"""Stage 2 on synthetic data only: hand-made scores and curves for the rules, a seeded random walk for the whole run."""

from __future__ import annotations

import copy
import json
import math

import pytest

from ewbot.backtest.runner import utc_ts
from ewbot.backtest.walkforward import folds
from ewbot.gtrend import holdout, research
from ewbot.gtrend.config import END_TS, INITIAL_EQUITY, MIN_TRAIN_TRADES, START_TS, WF_OOS_END, WF_OOS_START
from ewbot.gtrend.count import PROCEED, STOP, gtrend_hashes
from ewbot.gtrend.data import DataWindowError
from ewbot.gtrend.engine import EquityPoint, SimResult, Trade
from ewbot.gtrend.research import ResearchError, conditions, evaluate, pick
from tests.gtrend.helpers import H, count_report, random_walk

ALL = (20, 40, 55, 100)
ENOUGH = dict.fromkeys(ALL, MIN_TRAIN_TRADES)


# ----------------------------------------------------------------------------- the pick of one training window


def test_the_fixed_values_of_stage_2():
    assert MIN_TRAIN_TRADES == 12
    f = folds()
    assert len(f) == 10 and f[0][2] == utc_ts(WF_OOS_START) and f[-1][3] == utc_ts(WF_OOS_END) == END_TS
    assert f[0][0] == START_TS  # the first training window starts with the data


def test_the_score_is_the_mean_calmar_of_a_candidate_and_its_neighbours():
    # 20: (1 + 2) / 2 = 1.5; 40: (1 + 2 + 3) / 3 = 2; 55: (2 + 3 + 0) / 3 = 1.67; 100: (3 + 0) / 2 = 1.5. Not 55, the highest
    # single Calmar.
    assert pick({20: 1.0, 40: 2.0, 55: 3.0, 100: 0.0}, ENOUGH, ALL) == 40


def test_a_candidate_needs_12_entries_and_a_finite_calmar():
    calmar = {20: 9.0, 40: 1.0, 55: 1.0, 100: 1.0}
    assert pick(calmar, ENOUGH, ALL) == 20  # (9 + 1) / 2 = 5
    assert pick(calmar, {**ENOUGH, 20: 11}, ALL) == 40  # 20 is out: 40 scores (1 + 1) / 2 = 1, a tie, the smaller N
    assert pick({**calmar, 20: math.inf}, ENOUGH, ALL) == 40
    assert pick({**calmar, 20: math.nan}, ENOUGH, ALL) == 40
    assert pick({40: 1.0, 55: 1.0, 100: 1.0}, ENOUGH, ALL) == 40  # a candidate without a score is out


def test_an_ineligible_neighbour_is_left_out_of_the_mean():
    # 40 has too few entries. 20 has no eligible neighbour left. 55: (5 + 1) / 2 = 3; 100: (5 + 1) / 2 = 3: a tie on the
    # score, so the higher own Calmar wins: 55.
    assert pick({20: 100.0, 40: 100.0, 55: 5.0, 100: 1.0}, {**ENOUGH, 40: 0}, ALL) == 55


def test_a_lone_eligible_candidate_is_not_picked():
    assert pick({20: 9.0, 40: 1.0, 55: 1.0, 100: 1.0}, {20: 12, 40: 0, 55: 0, 100: 0}, ALL) is None
    assert pick({20: 9.0, 40: 1.0, 55: 9.0, 100: 1.0}, {20: 12, 40: 0, 55: 12, 100: 0}, ALL) is None  # 20 and 55 are not adjacent
    assert pick({}, {}, ALL) is None


def test_neighbours_are_adjacent_among_the_candidates_that_reached_stage_2():
    # With N = 40 left out by stage 1, 20 and 55 are neighbours: 20 scores (9 + 1) / 2 = 5.
    assert pick({20: 9.0, 55: 1.0, 100: 1.0}, ENOUGH, (20, 55, 100)) == 20
    # Two candidates: both score the same mean, the higher own Calmar wins.
    assert pick({20: 1.0, 40: 3.0}, ENOUGH, (20, 40)) == 40
    assert pick({20: 2.0, 40: 2.0}, ENOUGH, (40, 20)) == 20  # a full tie: the smaller N, whatever the order given


def test_ties_go_to_the_higher_own_calmar_then_to_the_smaller_n():
    # 20: (2 + 2) / 2 = 2; 40: (2 + 2 + 1) / 3 = 1.67; 55: (2 + 1 + 3) / 3 = 2; 100: (1 + 3) / 2 = 2. Three scores of 2:
    # the own Calmars are 2, 1 and 3, so 100.
    assert pick({20: 2.0, 40: 2.0, 55: 1.0, 100: 3.0}, ENOUGH, ALL) == 100
    # 20: (3 + 1) / 2 = 2; 40 and 55: 5 / 3; 100: (1 + 3) / 2 = 2. Same score, same own Calmar: the smaller N.
    assert pick({20: 3.0, 40: 1.0, 55: 1.0, 100: 3.0}, ENOUGH, ALL) == 20
    # All four at 1.0: every score is 1.0 and every own Calmar is 1.0: the smallest N.
    assert pick(dict.fromkeys(ALL, 1.0), ENOUGH, ALL) == 20


# ----------------------------------------------------------------------------- stitching


def curve(values: list[float], t0: int = 0) -> tuple[EquityPoint, ...]:
    return tuple(EquityPoint(t0 + i * H, v) for i, v in enumerate(values))


def trade(entry_ts: int, direction: int = 1, pnl: float = 1.0) -> Trade:
    return Trade(entry_ts, entry_ts + H, direction, 1, 100.0, 101.0, 90.0, pnl, 0.0, 0.0, "EXIT", 0.1)


def result(values: list[float], entries: list[tuple[int, int, float]]) -> SimResult:
    trades = tuple(trade(ts, d, p) for ts, d, p in entries)
    return SimResult(tuple(t.entry_ts for t in trades), trades, curve(values), 0, None)


def test_the_stitched_curve_compounds_the_hourly_returns_of_each_fold_s_pick(monkeypatch):
    # Two folds of 2 hours each, tests [4h, 6h) and [6h, 8h). The scores are given: fold 1 picks 20, fold 2 picks 40.
    a = result([100, 100, 100, 100, 110, 121, 121, 121], [(4 * H, 1, 5.0), (7 * H, -1, -2.0)])  # +10%, +10% in fold 1
    b = result([50, 50, 50, 50, 50, 50, 25, 50], [(6 * H, -1, 7.0)])  # -50%, +100% in fold 2
    scores = iter([({20: 2.0, 40: 1.0}, {20: 12, 40: 12}), ({20: 1.0, 40: 2.0}, {20: 12, 40: 12})])
    monkeypatch.setattr(research, "_train_scores", lambda results, t0, t1: next(scores))
    ev = evaluate({20: a, 40: b}, [(0, 4 * H, 4 * H, 6 * H), (2 * H, 6 * H, 6 * H, 8 * H)], 1_000.0)
    assert [(p.ts, round(p.equity, 9)) for p in ev["stitched"]] == [
        (3 * H, 1_000.0), (4 * H, 1_100.0), (5 * H, 1_210.0), (6 * H, 605.0), (7 * H, 1_210.0)]
    assert [r["chosen"] for r in ev["folds"]] == [20, 40]
    assert [(t.entry_ts, t.direction) for t in ev["oos_trades"]] == [(4 * H, 1), (6 * H, -1)]  # each fold's own pick only
    assert (ev["final"], ev["final_from_fold"]) == (40, 1)
    assert ev["folds"][0]["oos"]["total_return"] == pytest.approx(0.21)


def test_a_fold_with_nothing_to_pick_stays_flat_and_the_final_candidate_is_the_last_pick(monkeypatch):
    a = result([100, 100, 100, 100, 110, 121, 121, 242], [])
    scores = iter([({20: 2.0, 40: 1.0}, {20: 12, 40: 12}), ({20: 2.0, 40: 1.0}, {20: 0, 40: 0})])
    monkeypatch.setattr(research, "_train_scores", lambda results, t0, t1: next(scores))
    ev = evaluate({20: a, 40: a}, [(0, 4 * H, 4 * H, 6 * H), (2 * H, 6 * H, 6 * H, 8 * H)], 1_000.0)
    assert [(p.ts, round(p.equity, 9)) for p in ev["stitched"]] == [
        (3 * H, 1_000.0), (4 * H, 1_100.0), (5 * H, 1_210.0), (6 * H, 1_210.0), (7 * H, 1_210.0)]
    assert [r["chosen"] for r in ev["folds"]] == [20, None] and ev["folds"][1]["oos"] is None
    assert (ev["final"], ev["final_from_fold"]) == (20, 0)  # not the last fold: condition 5 fails


def test_the_training_scores_come_from_the_training_window_of_each_single_run():
    # 13 entries, hours 1-13. Training window [0, 12h): 11 of them; [2h, 14h): 12.
    res = result([100.0 + i for i in range(16)], [(i * H, 1, 1.0) for i in range(1, 14)])
    calmar, ntr = research._train_scores({20: res}, 0, 12 * H)
    assert ntr == {20: 11} and calmar == {20: 0.0}  # a curve that never falls: max drawdown 0, Calmar 0.0 by A's definition
    assert research._train_scores({20: res}, 2 * H, 14 * H)[1] == {20: 12}


# ----------------------------------------------------------------------------- the verdict

GOOD = {"total_return": 0.5, "max_dd": 0.30, "sharpe": 1.2, "calmar": 0.9}
BH = {"total_return": 10.0, "max_dd": 0.77, "sharpe": 1.1, "calmar": 0.8}


def test_all_five_conditions_pass_together():
    c = conditions(GOOD, BH, 9, 10)
    assert c == {"oos_return_gt_0": True, "oos_max_dd_le_30pct": True, "sharpe_gt_buy_hold": True,
                 "calmar_gt_buy_hold": True, "final_from_last_fold": True, "passed": True}


@pytest.mark.parametrize(
    ("oos", "final_from_fold", "failed"),
    [
        ({**GOOD, "total_return": 0.0}, 9, "oos_return_gt_0"),  # strict
        ({**GOOD, "max_dd": 0.3001}, 9, "oos_max_dd_le_30pct"),  # 30% itself passes (GOOD)
        ({**GOOD, "sharpe": 1.1}, 9, "sharpe_gt_buy_hold"),  # strict
        ({**GOOD, "calmar": 0.8}, 9, "calmar_gt_buy_hold"),  # strict
        (GOOD, 8, "final_from_last_fold"),
        (GOOD, None, "final_from_last_fold"),
    ],
)
def test_each_condition_fails_alone(oos, final_from_fold, failed):
    c = conditions(oos, BH, final_from_fold, 10)
    assert c["passed"] is False
    assert [k for k, ok in c.items() if not ok and k != "passed"] == [failed]


def test_sides_split_the_trades_into_longs_and_shorts():
    s = research.sides([trade(0, 1, 5.0), trade(H, 1, -2.0), trade(2 * H, -1, 7.5)])
    assert s == {"long": {"n": 2, "pnl": 3.0}, "short": {"n": 1, "pnl": 7.5}}


# ----------------------------------------------------------------------------- stage 1's report as the entry ticket

WALK = random_walk(START_TS, END_TS)


def test_the_stage_2_candidates_are_decided_again_from_the_report_s_counts():
    assert research.stage2_candidates(count_report(WALK)) == (20, 40, 55, 100)
    assert research.stage2_candidates(count_report(WALK, (390, 234, 204, 83))) == (20, 40, 55)
    with pytest.raises(ResearchError, match="did not pass"):
        research.stage2_candidates(count_report(WALK, (390, 83, 84, 22)))
    edited = count_report(WALK, (390, 234, 204, 83))
    edited["stage2_candidates"] = [20, 40, 55, 100]
    with pytest.raises(ResearchError, match="do not follow"):
        research.stage2_candidates(edited)
    with pytest.raises(ResearchError, match="no usable counts"):
        research.stage2_candidates({"candidates": [{"n": 20}]})


def test_a_changed_frozen_file_is_refused(monkeypatch):
    rep = count_report(WALK)
    research.check_frozen(rep)
    for name in ("config.py", "rules.py", "engine.py"):
        changed = copy.deepcopy(rep)
        changed["code"][name] = "0" * 64
        with pytest.raises(ResearchError, match=name.replace(".", r"\.")):
            research.check_frozen(changed)
    with pytest.raises(ResearchError, match="does not record"):
        research.check_frozen({"code": {"config.py": rep["code"]["config.py"]}})


def test_changed_strategy_a_modules_are_refused(monkeypatch):
    rep = count_report(WALK)
    research.check_a_modules(rep)
    for rel in ("risk/sizing.py", "execution/costs.py"):
        changed = copy.deepcopy(rep)
        changed["a_modules"][rel] = "0" * 64
        with pytest.raises(ResearchError, match=rel.replace(".", r"\.")):
            research.check_a_modules(changed)
    missing = copy.deepcopy(rep)
    del missing["a_modules"]
    for bad in (missing, {**rep, "a_modules": {"risk/sizing.py": rep["a_modules"]["risk/sizing.py"]}}, {**rep, "a_modules": []}):
        with pytest.raises(ResearchError, match="does not record"):
            research.check_a_modules(bad)
    monkeypatch.setattr(research, "a_module_hashes", lambda: {**rep["a_modules"], "indicators.py": "0" * 64})
    with pytest.raises(ResearchError, match=r"indicators\.py"):
        research.check_a_modules(rep)


def _repo(root):
    from tests.gtrend.test_holdout import git

    root.mkdir(exist_ok=True)
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    (root / "README.md").write_text("x\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "init")


def test_the_count_report_is_read_with_the_sha256_of_its_bytes(tmp_path):
    from tests.gtrend.helpers import commit_reports

    _repo(tmp_path)
    path = tmp_path / "reports" / "gtrend-count.json"
    path.parent.mkdir()
    with pytest.raises(ResearchError, match="comes first"):
        research.load_count_report(path)
    path.write_text(json.dumps(count_report(WALK), indent=1), encoding="utf-8")
    commit_reports(tmp_path, path)
    rep, sha = research.load_count_report(path)
    assert rep["kind"] == "ewbot-gtrend-count" and sha == research.file_sha256(path) and len(sha) == 64
    path.write_text(json.dumps({"kind": "ewbot-strate-count"}), encoding="utf-8")
    commit_reports(tmp_path, path)
    with pytest.raises(ResearchError, match="not a strategy-G stage-1 report"):
        research.load_count_report(path)


def test_stage_2_takes_a_count_report_only_when_it_is_committed_in_head_byte_for_byte(tmp_path, monkeypatch):
    from tests.gtrend.helpers import commit_reports
    from tests.gtrend.test_holdout import git

    _repo(tmp_path)
    path = tmp_path / "reports" / "gtrend-count.json"
    path.parent.mkdir()
    text = json.dumps(count_report(WALK), indent=1)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ResearchError, match="stage-1 report.*not committed in git HEAD"):  # on disk only
        research.load_count_report(path)
    commit_reports(tmp_path, path)
    assert research.load_count_report(path)[1] == research.file_sha256(path)  # the committed one is accepted
    path.write_text(text + "\n ", encoding="utf-8")  # a rerun's report written over it, or an edit
    with pytest.raises(ResearchError, match="stage-1 report.*not byte for byte"):
        research.load_count_report(path)
    other = tmp_path / "reports" / "other.json"  # a second run's report at another path
    other.write_text(text.replace("1", "2", 1), encoding="utf-8")
    with pytest.raises(ResearchError, match="not committed in git HEAD"):
        research.load_count_report(other)
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr("ewbot.gtrend.holdout._git", lambda *a, **kw: (_ for _ in ()).throw(
        holdout.HoldoutGError("git is not available")))  # git cannot be asked: refused
    with pytest.raises(ResearchError, match="git cannot be asked"):
        research.load_count_report(path)
    assert git(tmp_path, "status", "--porcelain", "--untracked-files=no").strip() == ""


# ----------------------------------------------------------------------------- the whole stage on a random walk


@pytest.fixture(scope="module")
def walk_report() -> dict:
    return research.walk_forward(WALK, count_report(WALK, (390, 234, 204, 83)), "c" * 64)


def test_the_whole_walk_forward_runs_on_the_candidates_of_stage_1_and_reports_them(walk_report):
    rep = walk_report
    assert rep["kind"] == "ewbot-gtrend-walkforward" and rep["candidates"] == [20, 40, 55]
    assert rep["count_sha256"] == "c" * 64 and rep["code"] == count_report(WALK)["code"]
    assert rep["data_sha256"] == count_report(WALK)["data"]["sha256"]
    assert rep["gtrend_code"] == gtrend_hashes() and {"config.py", "research.py", "holdout.py", "count.py"} <= set(rep["gtrend_code"])
    assert rep["window"]["oos_start_ts"] == utc_ts("2019-01-01") and rep["window"]["oos_end_ts"] == END_TS
    assert len(rep["folds"]) == 10 and rep["min_train_trades"] == 12
    for row in rep["folds"]:
        assert set(row["train_calmar"]) == set(row["train_trades"]) == {"20", "40", "55"}
        assert row["chosen"] in (20, 40, 55, None)
    assert rep["conditions"] == conditions(rep["oos"], rep["buy_hold"], rep["final_from_fold"], 10)
    assert rep["verdict"] == (PROCEED if rep["conditions"]["passed"] else STOP)
    assert rep["buy_hold"]["n_trades"] == 1
    assert set(rep["info"]["skipped_orders"]) == set(rep["info"]["full_window_trades"]) == {"20", "40", "55"}
    assert rep["info"]["oos_sides"]["long"]["n"] + rep["info"]["oos_sides"]["short"]["n"] == rep["oos"]["n_trades"] > 0
    json.dumps(rep, allow_nan=False)


def test_the_stitched_curve_of_the_whole_run_is_the_product_of_the_folds(walk_report):
    growth = 1.0
    for row in walk_report["folds"]:
        if row["oos"] is not None:
            growth *= 1.0 + row["oos"]["total_return"]
    assert walk_report["oos"]["total_return"] == pytest.approx(growth - 1.0)


def test_the_printed_lines_show_the_folds_both_curves_the_conditions_and_the_verdict(walk_report):
    lines = research.report_lines(walk_report)
    assert sum(line.startswith("fold ") for line in lines) == 10
    assert any(line.startswith("out of sample: return ") for line in lines)
    assert any(line.startswith("buy & hold: return ") for line in lines)
    assert sum(line.startswith(("ok  ", "FAIL")) for line in lines) == 5
    assert f"verdict: {walk_report['verdict']}" in lines


def test_the_walk_forward_refuses_other_bars_a_failed_stage_1_changed_code_and_2024():
    rep = count_report(WALK)
    other = random_walk(START_TS, END_TS, seed=8)
    with pytest.raises(ResearchError, match="not the ones stage 1 counted"):
        research.walk_forward(other, rep, "c" * 64)
    with pytest.raises(ResearchError, match="did not pass"):
        research.walk_forward(WALK, count_report(WALK, (10, 10, 10, 10)), "c" * 64)
    changed = copy.deepcopy(rep)
    changed["code"]["engine.py"] = "0" * 64
    with pytest.raises(ResearchError, match="engine"):
        research.walk_forward(WALK, changed, "c" * 64)
    other_a = copy.deepcopy(rep)
    other_a["a_modules"]["risk/sizing.py"] = "0" * 64
    with pytest.raises(ResearchError, match=r"risk/sizing\.py"):
        research.walk_forward(WALK, other_a, "c" * 64)
    late = random_walk(START_TS, END_TS + H)
    with pytest.raises(DataWindowError, match="2024"):
        research.walk_forward(late, rep, "c" * 64)


@pytest.mark.parametrize("data", [None, "x", 5, [], ["sha256"]])
def test_a_count_report_whose_data_is_not_a_mapping_raises_research_error(data):
    bad = copy.deepcopy(count_report(WALK))
    bad["data"] = data
    with pytest.raises(ResearchError, match="not the ones stage 1 counted|data"):
        research.walk_forward(WALK, bad, "c" * 64)
    del bad["data"]
    with pytest.raises(ResearchError):
        research.walk_forward(WALK, bad, "c" * 64)


# ----------------------------------------------------------------------------- reading a stage-2 report back (for the lock)


def passing(rep: dict) -> dict:
    """The report with numbers that pass, its conditions and verdict made consistent."""
    out = copy.deepcopy(rep)
    out["oos"].update(GOOD)
    out["buy_hold"].update(BH)
    out["final"], out["final_from_fold"] = 40, 9
    out["folds"][9]["chosen"] = 40
    out["conditions"] = conditions(out["oos"], out["buy_hold"], 9, 10)
    out["verdict"] = PROCEED
    return out


def test_a_passed_report_gives_its_final_candidate_and_an_inconsistent_or_failed_one_is_refused(walk_report):
    good = passing(walk_report)
    assert research.verify_report(good) == 40
    failed = copy.deepcopy(good)
    failed["oos"]["total_return"] = -0.1
    with pytest.raises(ResearchError, match="does not follow"):
        research.verify_report(failed)  # the numbers changed, the verdict did not
    failed["conditions"] = conditions(failed["oos"], failed["buy_hold"], 9, 10)
    failed["verdict"] = STOP
    with pytest.raises(ResearchError, match="did not pass"):
        research.verify_report(failed)
    with pytest.raises(ResearchError, match="not a strategy-G stage-2 report"):
        research.verify_report({"kind": "ewbot-gtrend-count"})
    outside = {**good, "final": 100}  # 100 did not reach stage 2 in this report
    with pytest.raises(ResearchError, match="did not pass"):
        research.verify_report(outside)
    assert INITIAL_EQUITY == 10_000.0


def test_a_report_whose_final_differs_from_its_fold_s_pick_is_refused(walk_report):
    good = passing(walk_report)
    assert research.verify_report(good) == 40
    other = copy.deepcopy(good)
    other["final"] = 55  # a stage-2 candidate, but not what fold 10 picked
    assert 55 in other["candidates"]
    with pytest.raises(ResearchError, match="final fold.s pick"):
        research.verify_report(other)
    stray = copy.deepcopy(good)
    stray["final_from_fold"] = 99  # no such fold
    stray["conditions"] = conditions(stray["oos"], stray["buy_hold"], 99, 10)
    with pytest.raises(ResearchError):
        research.verify_report(stray)
