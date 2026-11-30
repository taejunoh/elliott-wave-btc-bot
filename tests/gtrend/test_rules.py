from __future__ import annotations

import math

import numpy as np
import pytest

from ewbot.backtest.runner import utc_ts
from ewbot.backtest.walkforward import HOLDOUT_START
from ewbot.config import BotConfig
from ewbot.data.candles import fill_gaps
from ewbot.gtrend import config
from ewbot.gtrend.rules import Levels, atr_4h, bars_4h, channel_high, channel_low, decide, levels
from ewbot.types import H1, H4
from tests.gtrend.helpers import B, H, T0, at, bar4, base, frame, long_setup, quiet

NAN = float("nan")


def test_the_fixed_values_of_the_rules_and_the_costs():
    assert config.BAR == H4 == B == 4 * H1
    assert config.CANDIDATES == (20, 40, 55, 100)
    assert [config.exit_bars(n) for n in config.CANDIDATES] == [10, 20, 27, 50]
    assert (config.ATR_BARS, config.ATR_STOP_MULT) == (20, 2.0)
    assert (config.RISK.risk_pct, config.RISK.max_leverage) == (0.02, 3.0)
    assert (config.COSTS.fee_rate, config.COSTS.slippage, config.COSTS.funding_apr_long) == (0.00114, 0.0005, 0.10)
    assert (config.COSTS.contract_size, config.COSTS.apply_min_fee) == (0.01, False)
    dear = config.scaled_costs(config.COST_MULT)
    assert config.COST_MULT == 1.5
    assert (dear.fee_rate, dear.slippage) == (pytest.approx(0.00171), pytest.approx(0.00075))
    assert (dear.funding_apr_long, dear.contract_size, dear.apply_min_fee) == (0.10, 0.01, False)  # funding is not scaled


def test_the_fixed_values_of_the_stages():
    assert config.INITIAL_EQUITY == BotConfig().initial_equity == 10_000.0
    assert config.COUNT_EQUITY == 1e60 and config.MAX_DD == 0.30
    assert config.START_TS == utc_ts("2017-01-01") == T0
    assert config.END_TS == utc_ts("2024-01-01") == HOLDOUT_START == config.HOLDOUT_START
    assert (config.MONTHS, config.GATE_MEDIAN_ENTRIES, config.MAX_MISSING_HOURS) == (84, 84, 300)
    assert config.MIN_TRAIN_TRADES == 12
    assert (config.WF_OOS_START, config.WF_OOS_END) == ("2019-01-01", "2024-01-01")
    assert config.REPLAY_ANCHOR == utc_ts("2023-10-01")
    assert (config.END_TS - config.REPLAY_ANCHOR) // H4 == 552
    assert config.SPLIT_TS == utc_ts("2026-09-21")
    assert config.WINDOW_END_TS == utc_ts("2026-11-22")
    assert config.MIN_LAST_BAR_TS == utc_ts("2026-11-22") - H1  # 2026-11-21 23:00 UTC
    assert config.HOLDOUT_MAX_MISSING_HOURS == 125


# ----------------------------------------------------------------------------- 4h bars


def test_a_4h_bar_runs_from_its_first_hour_to_its_fourth_on_the_utc_grid():
    d = bars_4h(frame(bar4(0, 10.0, 12.0, 9.0, 11.0), bar4(1, 20.0, 22.0, 19.0, 21.0)))
    assert d["ts"].tolist() == [T0, T0 + B]
    assert d.loc[0, ["open", "high", "low", "close"]].tolist() == [10.0, 12.0, 9.0, 11.0]
    assert d.loc[1, ["open", "high", "low", "close"]].tolist() == [20.0, 22.0, 19.0, 21.0]
    assert all(ts % B == 0 for ts in d["ts"])  # 00, 04, 08, 12, 16, 20 UTC


def test_incomplete_4h_bars_make_no_bar():
    rows = bar4(0, 10.0, 12.0, 9.0, 11.0)[1:] + bar4(1, 20.0, 22.0, 19.0, 21.0) + bar4(2, 30.0, 32.0, 29.0, 31.0)[:3]
    assert bars_4h(frame(rows))["ts"].tolist() == [T0 + B]


def test_filled_hours_belong_to_the_4h_bar_and_mark_it_synthetic():
    raw = frame(bar4(0, 10.0, 12.0, 9.0, 11.0)[:3], bar4(1, 20.0, 22.0, 19.0, 21.0))  # bar 0 lost its last hour
    assert bars_4h(raw)["ts"].tolist() == [T0 + B]  # before fill_gaps the bar is incomplete
    d = bars_4h(fill_gaps(raw))
    assert d["ts"].tolist() == [T0, T0 + B]
    assert d["synthetic"].tolist() == [True, False]
    assert d.loc[0, "close"] == 10.0  # the filled hour is flat at the previous close


# ----------------------------------------------------------------------------- channels


def test_a_channel_holds_the_bars_before_the_bar_not_the_bar_itself():
    up = channel_high(np.array([10.0, 11.0, 12.0, 50.0, 13.0]), 2)
    dn = channel_low(np.array([5.0, 4.0, 3.0, 1.0, 2.0]), 2)
    assert np.isnan(up[:2]).all() and up[2:].tolist() == [11.0, 12.0, 50.0]  # index 3: 12, not its own 50
    assert np.isnan(dn[:2]).all() and dn[2:].tolist() == [4.0, 3.0, 1.0]  # index 3: 3, not its own 1


def test_a_later_bar_never_changes_an_earlier_channel():
    high = np.array([10.0, 11.0, 12.0, 50.0, 13.0])
    changed = high.copy()
    changed[4] = 999.0
    np.testing.assert_array_equal(channel_high(high, 2), channel_high(changed, 2))
    changed[3] = 999.0  # non-vacuity: the channel of index 4 does read index 3
    assert channel_high(changed, 2)[4] == 999.0


def test_the_entry_and_exit_channels_cover_n_and_n_over_2_bars():
    bars = [quiet(i, 100.0) for i in range(21)]
    bars[5] = bar4(5, 100.0, 140.0, 60.0, 100.0)  # in the 20 bars before bar 20, not in the 10 bars before it
    lv = levels(fill_gaps(frame(*bars)), 20)[at(20, 3)]
    assert (lv.upper, lv.lower, lv.exit_upper, lv.exit_lower) == (140.0, 60.0, 105.0, 95.0)


def test_there_is_no_entry_channel_before_n_bars_and_levels_are_keyed_by_the_last_hour():
    lv = levels(fill_gaps(frame(*long_setup())), 20)
    assert set(lv) == {at(i, 3) for i in range(21)}
    assert math.isnan(lv[at(19, 3)].upper)  # 19 earlier bars
    assert lv[at(19, 3)].exit_upper == 105.0  # 10 earlier bars exist
    assert lv[at(20, 3)] == Levels(109.0, 105.0, 95.0, 105.0, 95.0, 10.0)


# ----------------------------------------------------------------------------- ATR


def test_atr_is_wilder_over_20_bars_and_includes_the_bar_it_is_read_on():
    atr = atr_4h(bars_4h(frame(*base(), bar4(20, 100.0, 111.0, 99.0, 110.0))))
    assert np.isnan(atr[:19]).all()
    assert atr[19] == 10.0  # every true range of bars 0-19 is 10
    assert atr[20] == pytest.approx((10.0 * 19 + 12.0) / 20)  # bar 20's true range: 111 - 99 = 12


# ----------------------------------------------------------------------------- the decision


def lv(close: float, upper: float = 105.0, lower: float = 95.0, xup: float = 103.0, xdn: float = 97.0) -> Levels:
    return Levels(close, upper, lower, xup, xdn, 10.0)


@pytest.mark.parametrize(
    ("direction", "level", "want"),
    [
        (0, lv(105.1), (False, 1)),
        (0, lv(105.0), (False, 0)),  # strict
        (0, lv(94.9), (False, -1)),
        (0, lv(95.0), (False, 0)),  # strict
        (0, lv(100.0), (False, 0)),
        (0, lv(200.0, upper=NAN, lower=NAN), (False, 0)),  # no channel, no signal
        (0, lv(1.0, upper=NAN, lower=NAN), (False, 0)),
        (1, lv(200.0), (False, 0)),  # no second entry
        (1, lv(97.0), (False, 0)),  # strict
        (1, lv(96.9), (True, 0)),  # exit only
        (1, lv(95.0), (True, 0)),  # exit only: the N-bar channel is strict too
        (1, lv(94.9), (True, -1)),  # flip
        (-1, lv(1.0), (False, 0)),
        (-1, lv(103.0), (False, 0)),
        (-1, lv(103.1), (True, 0)),
        (-1, lv(105.0), (True, 0)),
        (-1, lv(105.1), (True, 1)),
    ],
)
def test_decide(direction, level, want):
    assert decide(direction, level) == want


# ----------------------------------------------------------------------------- the same rules as strategy E (spec 6)

E_COMMIT = "1ef956fb519f199accd9e5aaf83eac4092eb6968"  # strategy E's code: branch docs/strategy-e, never merged


def _strategy_e_rules():
    """Strategy E's rules module as it ended, read from git and executed here; None when that commit is not in this clone.
    Nothing of E is on disk: its config and rules are registered as modules only while they are being executed."""
    import subprocess
    import sys
    import types
    from pathlib import Path

    import ewbot

    root = Path(ewbot.__file__).resolve().parents[2]
    sources = {}
    for name in ("config", "rules"):
        r = subprocess.run(["git", "-C", str(root), "show", f"{E_COMMIT}:src/ewbot/strate/{name}.py"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None
        sources[name] = r.stdout
    names = ("ewbot.strate", "ewbot.strate.config", "ewbot.strate.rules")
    saved = {k: sys.modules.get(k) for k in names}
    mods = {k: types.ModuleType(k) for k in names}
    try:
        sys.modules.update(mods)
        exec(compile(sources["config"], "strate/config.py", "exec"), mods["ewbot.strate.config"].__dict__)
        exec(compile(sources["rules"], "strate/rules.py", "exec"), mods["ewbot.strate.rules"].__dict__)
    finally:
        for k, old in saved.items():
            if old is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = old
    return mods["ewbot.strate.rules"]


def _ohlc(k: int) -> list[tuple[float, float, float, float]]:
    """k seeded bars (open, high, low, close): each opens at the previous close."""
    rng = np.random.default_rng(3)
    out, prev = [], 100.0
    for _ in range(k):
        c = prev * float(np.exp(rng.normal(0.0, 0.03)))
        hi = max(prev, c) * (1.0 + abs(float(rng.normal(0.0, 0.01))))
        lo = min(prev, c) * (1.0 - abs(float(rng.normal(0.0, 0.01))))
        out.append((prev, hi, lo, c))
        prev = c
    return out


def _spread(i: int, hours: int, o: float, hi: float, lo: float, c: float) -> list[dict]:
    """Bar i as ``hours`` hourly rows: flat at o, the high in hour 1, the low in hour 2, the close in the last hour."""
    rows = []
    for k in range(hours):
        close = c if k == hours - 1 else o
        rows.append({"ts": T0 + (i * hours + k) * H, "open": o, "high": max(o, close, hi if k == 1 else o),
                     "low": min(o, close, lo if k == 2 else o), "close": close, "volume": 1.0})
    return rows


def test_the_same_bars_give_strategy_e_s_channels_atr_and_decisions():
    """Spec 6: one OHLC series, fed to G as 4h bars and to E's own rule functions as daily bars, gives the same levels on
    every bar and the same decision from every position."""
    e = _strategy_e_rules()
    if e is None:
        pytest.skip(f"strategy E's commit {E_COMMIT[:7]} is not in this clone (it lives on a local branch)")
    series = _ohlc(140)
    g_df = fill_gaps(frame(*[_spread(i, 4, *bar) for i, bar in enumerate(series)]))
    e_df = fill_gaps(frame(*[_spread(i, 24, *bar) for i, bar in enumerate(series)]))
    for n in config.CANDIDATES:
        g_levels = [lv_ for _, lv_ in sorted(levels(g_df, n).items())]
        e_levels = [lv_ for _, lv_ in sorted(e.day_levels(e_df, n).items())]
        assert len(g_levels) == len(e_levels) == 140
        fields = ("close", "upper", "lower", "exit_upper", "exit_lower", "atr")
        for f in fields:
            np.testing.assert_array_equal([getattr(x, f) for x in g_levels], [getattr(x, f) for x in e_levels], err_msg=f"{n} {f}")
        decisions = [(decide(d, a), e.decide(d, b)) for a, b in zip(g_levels, e_levels) for d in (0, 1, -1)]
        assert all(x == y for x, y in decisions)
        if n == 20:  # non-vacuity: on this series N = 20 meets every kind of decision
            assert len({x for x, _ in decisions}) == 6
