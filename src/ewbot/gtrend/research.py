"""Stage 2 of strategy G (Plan 9 spec 5.2): the walk-forward on [2017-01-01, 2024-01-01).

Each candidate that reached stage 2 (stage 1's report: at least 84 entries) runs ONCE over the whole window on 10,000, with
G's costs and no loss limit; the folds slice those single runs (A's run_grid way). Folds are A's folds(): 24 months of
training, 6 of test, rolling by 6, test windows 2019H1 .. 2023H2.

Selection (A's pick_plateau rule on the one N axis): a candidate is eligible in a training window with at least
MIN_TRAIN_TRADES entries and a finite Calmar. Its neighbours are the candidates next to it in N order among those that
reached stage 2. Only an eligible candidate with at least one eligible neighbour can be picked. Score = mean Calmar of itself
and its eligible neighbours; the highest wins, ties go to the higher own Calmar, then to the smaller N. A fold with nothing to
pick stays flat.

Verdict on the stitched out-of-sample curve (2019-01-01 .. 2023-12-31): return > 0, max drawdown <= 30%, Sharpe and Calmar
above buy & hold of the same window with the same fee and slippage, and the final candidate picked in the last fold.

It runs only on the bars stage 1 counted (their sha256) and only while config.py, rules.py and engine.py are the files stage
1 recorded and the strategy-A modules the engine depends on are the ones stage 1 recorded. Its report records the sha256 of
every gtrend source file as it ran (gtrend_code): the lock is written only for the same files, so editing any of them after
this run, and running again, cannot produce a report that can be locked. Nothing here reads a bar from 2024 on."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from ewbot.backtest.benchmarks import buy_hold
from ewbot.backtest.metrics import compute_metrics
from ewbot.backtest.walkforward import folds
from ewbot.data.candles import fill_gaps
from ewbot.gtrend.config import COSTS, INITIAL_EQUITY, MAX_DD, MIN_TRAIN_TRADES, WF_OOS_END, WF_OOS_START
from ewbot.gtrend.count import PROCEED, STOP, a_module_hashes, decide, frozen_hashes, gtrend_hashes
from ewbot.gtrend.count import REPORT_KIND as COUNT_KIND
from ewbot.gtrend.data import bars_sha256, refuse_2024
from ewbot.gtrend.engine import EquityPoint, SimResult, Trade, simulate
from ewbot.types import H1

REPORT_KIND = "ewbot-gtrend-walkforward"
Fold = tuple[int, int, int, int]  # train start, train end, test start, test end
_NEXT = {
    PROCEED: "next: report to the user; the lock and the holdout need the user's approval",
    STOP: "spec 5: strategy G ends here; no lock, no 2024 data, no other variant",
}


class ResearchError(ValueError):
    """Stage 2 cannot run: stage 1 did not pass, or the code or the bars are not the ones stage 1 ran on."""


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_committed(path: Path, what: str, hint: str = "", exc: type[ValueError] = ResearchError) -> bytes:
    """The bytes of the stage report at ``path``, accepted only when the file is committed in git HEAD and is byte for byte the
    committed version. A stage report that was rewritten (a rerun written to another path, or edited) is refused with ``exc``;
    so is one git cannot be asked about. ``what`` names it in the message ("stage-1", "stage-2")."""
    from ewbot.gtrend.holdout import committed_bytes  # imported here: holdout.py imports this module

    p = Path(path)
    if not p.is_file():
        raise exc(f"{p} not found" + (f": {hint}" if hint else ""))
    head = committed_bytes(p)
    if head is None:
        raise exc(f"the {what} report {p} is not committed in git HEAD (or git cannot be asked): only the committed report of "
                  "the one run is accepted (commit it right after its run: git add -f, then git commit)")
    data = p.read_bytes()
    if data != head:
        raise exc(f"the {what} report {p} is not byte for byte the version committed in git HEAD: only the committed report "
                  "of the one run is accepted")
    return data


def load_count_report(path: Path) -> tuple[dict[str, Any], str]:
    """(stage 1's report, the sha256 of the file's bytes). The file must be committed in git HEAD and byte-identical to the
    committed version, so a stage-1 report written by a second run (to another path) is not accepted."""
    p = Path(path)
    data = read_committed(p, "stage-1", "stage 1 (`ewbot gtrend count`) comes first")
    try:
        rep = json.loads(data.decode("utf-8"))
    except ValueError as exc:
        raise ResearchError(f"{p} is not JSON: {exc}") from exc
    if not isinstance(rep, dict) or rep.get("kind") != COUNT_KIND:
        raise ResearchError(f"{p} is not a strategy-G stage-1 report")
    return rep, hashlib.sha256(data).hexdigest()


def check_frozen(count_report: Mapping[str, Any]) -> None:
    """Refuse unless config.py, rules.py and engine.py are byte for byte the files stage 1 recorded (spec 3)."""
    now, then = frozen_hashes(), count_report.get("code")
    if not isinstance(then, dict) or set(then) != set(now):
        raise ResearchError("the stage-1 report does not record the frozen files")
    changed = sorted(name for name in now if then[name] != now[name])
    if changed:
        raise ResearchError(f"{changed} changed after stage 1 ran: the frozen files must not change (report to the user)")


def check_a_modules(count_report: Mapping[str, Any]) -> None:
    """Refuse unless the strategy-A modules the engine depends on are byte for byte the ones stage 1 recorded."""
    now, then = a_module_hashes(), count_report.get("a_modules")
    if not isinstance(then, dict) or set(then) != set(now):
        raise ResearchError("the stage-1 report does not record the strategy-A modules")
    changed = sorted(rel for rel in now if then[rel] != now[rel])
    if changed:
        raise ResearchError(f"strategy-A modules {changed} changed after stage 1 ran (report to the user)")


def stage2_candidates(count_report: Mapping[str, Any]) -> tuple[int, ...]:
    """The candidates with at least 84 entries, decided again from the report's own counts."""
    try:
        totals = {int(row["n"]): int(row["entries"]) for row in count_report["candidates"]}
        verdict = decide(totals)
    except (KeyError, TypeError, ValueError) as exc:
        raise ResearchError(f"the stage-1 report has no usable counts: {exc!r}") from exc
    if verdict["verdict"] != PROCEED:
        raise ResearchError("stage 1 did not pass: strategy G ended at the count gate")
    if count_report.get("stage2_candidates") != verdict["stage2_candidates"]:
        raise ResearchError("the stage-1 report's stage2_candidates do not follow from its counts")
    return tuple(verdict["stage2_candidates"])


def run_candidates(df1h: pd.DataFrame, candidates: Sequence[int]) -> dict[int, SimResult]:
    """One run of each candidate over all of ``df1h``: G's costs and risk, 10,000, no loss limit."""
    refuse_2024(df1h)
    out: dict[int, SimResult] = {}
    for n in candidates:
        out[n] = simulate(df1h, n)
        print(f"[walkforward] N={n} done", file=sys.stderr, flush=True)
    return out


def _tie_key(x: float) -> float:
    """x rounded to 12 significant digits: equal means of differently sized sets compare equal."""
    return float(f"{x:.12g}")


def pick(calmar: Mapping[int, float], n_trades: Mapping[int, int], order: Sequence[int]) -> int | None:
    """The candidate of one training window, or None. ``order``: the stage-2 candidates in N order."""
    order = sorted(order)
    valid = {n for n in order if n_trades.get(n, 0) >= MIN_TRAIN_TRADES and math.isfinite(calmar.get(n, math.nan))}
    best: tuple[tuple[float, float], int] | None = None
    for i, n in enumerate(order):
        if n not in valid:
            continue
        near = [order[j] for j in (i - 1, i + 1) if 0 <= j < len(order) and order[j] in valid]
        if not near:
            continue  # a lone eligible candidate is a spike, not a plateau
        score = sum(calmar[m] for m in (n, *near)) / (1 + len(near))
        key = (_tie_key(score), _tie_key(calmar[n]))
        if best is None or key > best[0]:  # strictly greater: on a full tie the smaller N stays
            best = (key, n)
    return None if best is None else best[1]


def _train_scores(results: Mapping[int, SimResult], t0: int, t1: int) -> tuple[dict[int, float], dict[int, int]]:
    calmar: dict[int, float] = {}
    ntr: dict[int, int] = {}
    for n, res in results.items():
        m = compute_metrics(res.equity, res.trades, t0, t1)
        calmar[n], ntr[n] = m.calmar, m.n_trades
    return calmar, ntr


def _oos_returns(res: SimResult, t0: int, t1: int) -> list[tuple[int, float]]:
    """Hourly returns of the equity points with t0 <= ts < t1; the first is measured against the last point before t0."""
    out: list[tuple[int, float]] = []
    eq = res.equity
    for i in range(1, len(eq)):
        t = eq[i].ts
        if t < t0:
            continue
        if t >= t1:
            break
        prev = eq[i - 1].equity
        out.append((t, eq[i].equity / prev - 1.0 if prev > 0 else 0.0))
    return out


def evaluate(results: Mapping[int, SimResult], fold_list: Sequence[Fold], equity0: float = INITIAL_EQUITY) -> dict[str, Any]:
    """Pick on each training window, then stitch each fold's test slice of the picked candidate's hourly returns into one
    compounded curve. ``final`` is the pick of the LAST fold that picked anything, ``final_from_fold`` that fold's index."""
    order = sorted(results)
    rows: list[dict[str, Any]] = []
    stitched: list[EquityPoint] = []
    oos_trades: list[Trade] = []
    cur = float(equity0)
    if fold_list:
        stitched.append(EquityPoint(fold_list[0][2] - H1, cur))
    final: int | None = None
    final_from_fold: int | None = None
    for k, (tr0, tr1, te0, te1) in enumerate(fold_list):
        calmar, ntr = _train_scores(results, tr0, tr1)
        chosen = pick(calmar, ntr, order)
        row: dict[str, Any] = {"train": [tr0, tr1], "test": [te0, te1], "chosen": chosen,
                               "train_calmar": {str(n): calmar[n] for n in order},
                               "train_trades": {str(n): ntr[n] for n in order}, "oos": None}
        if chosen is None:
            stitched.extend(EquityPoint(t, cur) for t in range(te0, te1, H1))
        else:
            res = results[chosen]
            for t, r in _oos_returns(res, te0, te1):
                cur *= 1.0 + r
                stitched.append(EquityPoint(t, cur))
            oos_trades.extend(t for t in res.trades if te0 <= t.entry_ts < te1)
            row["oos"] = dataclasses.asdict(compute_metrics(res.equity, res.trades, te0, te1))
            final, final_from_fold = chosen, k
        rows.append(row)
    return {"folds": rows, "stitched": stitched, "oos_trades": oos_trades, "final": final, "final_from_fold": final_from_fold}


def conditions(oos: Mapping[str, Any], bh: Mapping[str, Any], final_from_fold: int | None, n_folds: int) -> dict[str, bool]:
    """Spec 5.2's five conditions; ``passed`` is all of them."""
    c = {
        "oos_return_gt_0": bool(oos["total_return"] > 0),
        "oos_max_dd_le_30pct": bool(oos["max_dd"] <= MAX_DD),
        "sharpe_gt_buy_hold": bool(oos["sharpe"] > bh["sharpe"]),
        "calmar_gt_buy_hold": bool(oos["calmar"] > bh["calmar"]),
        "final_from_last_fold": final_from_fold is not None and final_from_fold == n_folds - 1,
    }
    c["passed"] = all(c.values())
    return c


def sides(trades: Sequence[Trade]) -> dict[str, dict[str, float | int]]:
    """Entries and profit and loss of the longs and of the shorts (information only)."""
    out: dict[str, dict[str, float | int]] = {}
    for name, d in (("long", 1), ("short", -1)):
        sel = [t for t in trades if t.direction == d]
        out[name] = {"n": len(sel), "pnl": float(sum(t.pnl for t in sel))}
    return out


def walk_forward(df1h: pd.DataFrame, count_report: Mapping[str, Any], count_sha256: str) -> dict[str, Any]:
    """Stage 2's report. Refuses changed frozen files or strategy-A modules, a stage 1 that did not pass, and bars other
    than stage 1's."""
    check_frozen(count_report)
    check_a_modules(count_report)
    candidates = stage2_candidates(count_report)
    refuse_2024(df1h)
    data_sha = bars_sha256(df1h)
    data = count_report.get("data")
    if not isinstance(data, Mapping):
        raise ResearchError("the stage-1 report does not record its data")
    if data_sha != data.get("sha256"):
        raise ResearchError("the cached bars before 2024 are not the ones stage 1 counted")
    results = run_candidates(df1h, candidates)
    fold_list = folds()
    ev = evaluate(results, fold_list)
    oos0, oos1 = fold_list[0][2], fold_list[-1][3]
    oos = dataclasses.asdict(compute_metrics(ev["stitched"], ev["oos_trades"]))
    bh_equity, bh_trades = buy_hold(fill_gaps(df1h), oos0, oos1, COSTS, INITIAL_EQUITY)
    bh = dataclasses.asdict(compute_metrics(bh_equity, bh_trades))
    cond = conditions(oos, bh, ev["final_from_fold"], len(fold_list))
    return {
        "kind": REPORT_KIND,
        "window": {"start": "2017-01-01", "end": "2024-01-01", "oos_start": WF_OOS_START, "oos_end": WF_OOS_END,
                   "oos_start_ts": oos0, "oos_end_ts": oos1},
        "count_sha256": count_sha256,
        "code": frozen_hashes(),
        "gtrend_code": gtrend_hashes(),
        "data_sha256": data_sha,
        "candidates": list(candidates),
        "min_train_trades": MIN_TRAIN_TRADES,
        "folds": ev["folds"],
        "oos": oos,
        "buy_hold": bh,
        "final": ev["final"],
        "final_from_fold": ev["final_from_fold"],
        "conditions": cond,
        "verdict": PROCEED if cond["passed"] else STOP,
        "info": {
            "oos_sides": sides(ev["oos_trades"]),
            "skipped_orders": {str(n): results[n].skipped for n in candidates},
            "full_window_trades": {str(n): len(results[n].trades) for n in candidates},
        },
    }


def verify_report(rep: Mapping[str, Any]) -> int:
    """The final candidate of a stage-2 report that passed, with its verdict decided again from its own numbers."""
    try:
        ok = rep.get("kind") == REPORT_KIND
        cond = conditions(rep["oos"], rep["buy_hold"], rep["final_from_fold"], len(rep["folds"]))
        final = rep["final"]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ResearchError(f"not a strategy-G stage-2 report: {exc!r}") from exc
    if not ok:
        raise ResearchError("not a strategy-G stage-2 report")
    if cond != rep.get("conditions") or rep.get("verdict") != (PROCEED if cond["passed"] else STOP):
        raise ResearchError("the stage-2 report's verdict does not follow from its numbers")
    if not cond["passed"] or final not in rep.get("candidates", []):
        raise ResearchError("stage 2 did not pass: strategy G ended at the walk-forward")
    fold = rep["final_from_fold"]
    folds_ = rep["folds"]
    if not isinstance(fold, int) or isinstance(fold, bool) or not 0 <= fold < len(folds_) \
            or not isinstance(folds_[fold], Mapping) or folds_[fold].get("chosen") != final:
        raise ResearchError("the stage-2 report's final candidate is not its final fold's pick")
    return int(final)


def report_lines(rep: Mapping[str, Any]) -> list[str]:
    win, oos, bh, cond = rep["window"], rep["oos"], rep["buy_hold"], rep["conditions"]
    lines = [f"strategy G walk-forward, candidates {rep['candidates']}, out of sample {win['oos_start']} .. {win['oos_end']}"]
    for k, row in enumerate(rep["folds"]):
        o = row["oos"]
        tail = "flat (nothing to pick)" if o is None else (
            f"N={row['chosen']}: return {o['total_return']:+.2%}, max dd {o['max_dd']:.2%}, {o['n_trades']} trades")
        lines.append(f"fold {k + 1}: {tail}")
    for name, m in (("out of sample", oos), ("buy & hold", bh)):
        lines.append(f"{name}: return {m['total_return']:+.2%}, max dd {m['max_dd']:.2%}, Sharpe {m['sharpe']:.2f}, "
                     f"Calmar {m['calmar']:.2f}, {m['n_trades']} trades")
    lines.append(f"final candidate: N={rep['final']} (picked in fold {None if rep['final_from_fold'] is None else rep['final_from_fold'] + 1}"
                 f" of {len(rep['folds'])})")
    lines += [f"{'ok  ' if ok else 'FAIL'} {name}" for name, ok in cond.items() if name != "passed"]
    s = rep["info"]["oos_sides"]
    lines.append(f"information only - long: {s['long']['n']} trades, pnl {s['long']['pnl']:+.2f}; short: {s['short']['n']} trades, "
                 f"pnl {s['short']['pnl']:+.2f}; orders dropped at 0 contracts: {rep['info']['skipped_orders']}")
    lines.append(f"verdict: {rep['verdict']}")
    lines.append(_NEXT[rep["verdict"]])
    return lines
