"""Hand-computed paths. FREE = no fee, no slippage, no funding: 2% of 10,000 is 200, so a stop 20 away is 10 BTC = 1000 contracts."""

from __future__ import annotations

import pytest

from ewbot.config import RiskProfile
from ewbot.data.candles import entry_blackout, futures_closed
from ewbot.gtrend import engine
from ewbot.gtrend.config import COSTS, COUNT_EQUITY, MAX_DD, RISK
from ewbot.gtrend.engine import simulate
from tests.gtrend.helpers import (
    FREE,
    FUNDING_ONLY,
    NO_FUNDING,
    H,
    T0,
    at,
    bar4,
    base,
    flat,
    flip_path,
    frame,
    long_setup,
    quiet,
    short_setup,
    with_hour,
)

FEE = 0.00114  # G's fee a side; the slippage is 0.0005 a side


def check_consistent(res) -> None:
    assert res.entry_ts == tuple(t.entry_ts for t in res.trades)


# ----------------------------------------------------------------------------- entry, exit, flip


def test_a_long_fills_at_the_next_open_and_exits_at_the_open_after_the_short_channel_breaks():
    # Bar 31 closes at 100, below the 10-bar low of 105 and above the 20-bar low of 95: exit only, at bar 32's open, 101.
    df = frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 31)], bar4(31, 110.0, 110.0, 100.0, 100.0), quiet(32, 101.0))
    res = simulate(df, 20, FREE)
    assert res.entry_ts == (at(21),)
    (t,) = res.trades
    assert (t.entry_ts, t.direction, t.contracts, t.entry_price, t.stop) == (at(21), 1, 1000, 110.0, 90.0)
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(32), 101.0, "EXIT")
    assert t.pnl == pytest.approx(-90.0)  # (101 - 110) x 10 BTC
    assert t.r_multiple == pytest.approx(-0.45)  # -90 over a risk of 20 x 10 BTC
    eq = {p.ts: p.equity for p in res.equity}
    assert eq[at(20, 3)] == 10_000.0  # the signal bar: not filled yet
    assert eq[at(31, 3)] == pytest.approx(9_900.0)  # marked at 100: -10 x 10 BTC
    assert res.equity[-1].equity == pytest.approx(9_910.0)
    assert (res.skipped, res.halted_ts) == (0, None)
    check_consistent(res)


def test_a_short_mirrors_the_long():
    # Short at 90, stop 110. Bar 31 closes at 100, above the 10-bar high of 95 and below the 20-bar high of 105: exit only.
    df = frame(*short_setup(), *[quiet(i, 90.0) for i in range(21, 31)], bar4(31, 90.0, 100.0, 90.0, 100.0), quiet(32, 99.0))
    res = simulate(df, 20, FREE)
    (t,) = res.trades
    assert (t.entry_ts, t.direction, t.contracts, t.entry_price, t.stop) == (at(21), -1, 1000, 90.0, 110.0)
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(32), 99.0, "EXIT")
    assert t.pnl == pytest.approx(-90.0)  # (90 - 99) x 10 BTC


def test_a_flip_exits_and_enters_on_the_same_open():
    res = simulate(flip_path(), 20, FREE)
    assert res.entry_ts == (at(21), at(26))
    first, second = res.trades
    assert (first.exit_ts, first.exit_price, first.exit_reason) == (at(26), 92.0, "FLIP")
    assert first.pnl == pytest.approx(-180.0)  # (92 - 110) x 10 BTC; cash 9,820
    # Bar 25's true range: 115 - 90.5 = 24.5, so ATR = (10 x 19 + 24.5) / 20 = 10.725 and the stop is 92 + 21.45 = 113.45.
    # 2% of 9,820 = 196.4; 196.4 / 21.45 = 9.156 BTC = 915 contracts.
    assert (second.entry_ts, second.direction, second.contracts, second.entry_price) == (at(26), -1, 915, 92.0)
    assert second.stop == pytest.approx(113.45)
    assert (second.exit_ts, second.exit_price, second.exit_reason) == (at(26, 3), 92.0, "END")
    assert res.equity[-1].equity == pytest.approx(9_820.0)
    check_consistent(res)


def test_a_flip_with_g_s_fee_and_slippage_charges_each_fee_once_and_sizes_from_the_cash_after_the_close():
    # No funding, so the cash is easy to follow. Long: fill 110 x 1.0005 = 110.055, stop 90.055. size_contracts:
    # 110 - 90.055 + 0.0005 x (110 + 90.055) = 20.0450275; 200 / 20.0450275 = 9.9775 BTC = 997 contracts = 9.97 BTC.
    # Bar 25 never touches 90.055 (low 90.5). The flip at bar 26's open, 92: the long exits at 92 x 0.9995 = 91.954 and the
    # short enters at that same 91.954.
    res = simulate(flip_path(), 20, NO_FUNDING)
    first, second = res.trades
    fee_in1 = FEE * 110.055 * 9.97  # 1.250863
    fee_out1 = FEE * 91.954 * 9.97  # 1.045131
    gross1 = (91.954 - 110.055) * 9.97  # -18.101 x 9.97 = -180.466970
    assert (first.contracts, first.exit_ts, first.exit_reason) == (997, at(26), "FLIP")
    assert first.exit_price == pytest.approx(91.954)
    assert first.fees == pytest.approx(fee_in1 + fee_out1)  # 2.295994, once each
    assert first.pnl == pytest.approx(gross1 - fee_in1 - fee_out1)  # -182.762964
    # Cash after the close: 10,000 - 1.250863 - 180.466970 - 1.045131 = 9,817.237036. ATR 10.725 (bar 25's range 24.5), so
    # the stop is 91.954 + 21.45 = 113.404. size_contracts: 92 -> 113.404 is 21.404, plus 0.0005 x (92 + 113.404) = 0.102702,
    # so 21.506702; 2% of 9,817.237036 = 196.344741; 196.344741 / 21.506702 = 9.1295 BTC = 912 contracts.
    assert (second.entry_ts, second.direction, second.contracts) == (at(26), -1, 912)
    assert second.entry_price == pytest.approx(91.954) and second.stop == pytest.approx(113.404)
    cash_after_flip = 10_000.0 - fee_in1 + gross1 - fee_out1
    assert cash_after_flip == pytest.approx(9_817.237036, abs=1e-6)
    fee_in2 = FEE * 91.954 * 9.12  # 0.956027
    eq = {p.ts: p.equity for p in res.equity}
    # Hour 0 of bar 26 closes at 92: the short is 0.046 x 9.12 = 0.41952 in the red.
    assert eq[at(26, 0)] == pytest.approx(cash_after_flip - fee_in2 - 0.046 * 9.12)
    # The end: the short closes at 92 x 1.0005 = 92.046. Gross -(92.046 - 91.954) x 9.12 = -0.83904.
    fee_out2 = FEE * 92.046 * 9.12  # 0.956984
    gross2 = -(92.046 - 91.954) * 9.12
    assert (second.exit_ts, second.exit_reason) == (at(26, 3), "END")
    assert second.fees == pytest.approx(fee_in2 + fee_out2)
    assert second.pnl == pytest.approx(gross2 - fee_in2 - fee_out2)  # -2.752051
    assert res.equity[-1].equity == pytest.approx(cash_after_flip + gross2 - fee_in2 - fee_out2)
    assert res.equity[-1].equity == pytest.approx(9_814.484985, abs=1e-5)
    check_consistent(res)


def test_a_signal_bar_s_own_high_does_not_hide_its_breakout():
    assert simulate(frame(*long_setup(), quiet(21, 110.0)), 20, FREE).entry_ts == (at(21),)  # high 110 > close 109 on bar 20


def test_the_stop_distance_uses_the_atr_of_the_signal_bar():
    # Bar 20's true range is 30: ATR = (10 x 19 + 30) / 20 = 11, stop = 110 - 22 = 88; 200 / 22 = 9.09 BTC = 909 contracts.
    res = simulate(frame(*base(), bar4(20, 100.0, 130.0, 100.0, 110.0), quiet(21, 110.0)), 20, FREE)
    (t,) = res.trades
    assert (t.entry_price, t.stop, t.contracts, t.exit_reason) == (110.0, 88.0, 909, "END")


# ----------------------------------------------------------------------------- no signal


def test_no_entry_channel_no_entry():
    # Bar 19 closes at 109 but only 19 bars precede it; bar 20's channel then holds bar 19's high of 110, so 109 is no break.
    bars = [quiet(i, 100.0) for i in range(19)]
    res = simulate(frame(*bars, bar4(19, 100.0, 110.0, 100.0, 109.0), quiet(20, 109.0), quiet(21, 109.0)), 20, FREE)
    assert res.entry_ts == ()


def test_a_break_inside_the_bar_is_no_signal():
    res = simulate(frame(*base(), bar4(20, 100.0, 120.0, 80.0, 100.0), quiet(21, 100.0)), 20, FREE)
    assert res.entry_ts == ()


def test_there_is_no_signal_before_the_4h_bar_is_complete():
    # Bar 20 has its first 3 hours only, the third already at 109: no 4h bar, so no decision.
    last = with_hour(bar4(20, 100.0, 110.0, 100.0, 109.0), 2, 100.0, 110.0, 100.0, 109.0)[:3]
    assert simulate(frame(*base(), last), 20, FREE).entry_ts == ()


def test_a_signal_on_the_last_bar_never_fills():
    res = simulate(frame(*long_setup()), 20, FREE)
    assert res.entry_ts == () and res.trades == ()
    assert {p.equity for p in res.equity} == {10_000.0}


def test_a_filled_last_hour_counts_in_the_4h_bar():
    # Bar 20's last hour is missing: fill_gaps repeats hour 2's close, 109, which is the bar's close and breaks 105.
    last = with_hour(bar4(20, 100.0, 110.0, 100.0, 109.0), 2, 100.0, 110.0, 100.0, 109.0)[:3]
    res = simulate(frame(*base(), last, quiet(21, 110.0)), 20, FREE)
    assert res.entry_ts == (at(21),)
    assert [p.ts for p in res.equity] == [T0 + k * H for k in range(22 * 4)]  # one point per hour, the filled one too


def test_a_size_of_zero_fills_no_entry_and_is_counted_as_skipped():
    # 0.000001 x 10,000 = 0.01 of risk over a stop 20 away is far below one contract.
    tiny = RiskProfile("tiny", 0.000001, 3.0)
    res = simulate(frame(*long_setup(), quiet(21, 110.0)), 20, FREE, tiny)
    assert res.entry_ts == () and res.trades == () and res.skipped == 1


def test_the_count_s_capital_never_sizes_to_zero():
    # The same tiny risk on 1e60 of capital is 1e54 of risk: far above one contract. Stage 1 runs on that capital.
    tiny = RiskProfile("tiny", 0.000001, 3.0)
    res = simulate(frame(*long_setup(), quiet(21, 110.0)), 20, FREE, tiny, COUNT_EQUITY)
    assert res.entry_ts == (at(21),) and res.skipped == 0 and res.trades[0].contracts > 0
    both = simulate(flip_path(), 20, COSTS, RISK, COUNT_EQUITY)
    assert both.entry_ts == (at(21), at(26)) and both.skipped == 0


def test_the_leverage_cap_holds():
    # Quiet bars with a range of 0.2 and a bar 20 with a range of 1: ATR = (0.2 x 19 + 1) / 20 = 0.24, stop = 110 - 0.48.
    # The risk alone asks for 200 / 0.48 = 416 BTC. The cap is 10,000 x 3 / 110 = 272.72 BTC = 27,272 contracts.
    bars = [bar4(i, 100.0, 100.1, 99.9, 100.0) for i in range(20)]
    res = simulate(frame(*bars, bar4(20, 100.0, 101.0, 100.0, 100.9), flat(21, 110.0)), 20, FREE)
    (t,) = res.trades
    assert t.contracts == 27_272 and t.stop == pytest.approx(109.52)


def test_n_below_the_atr_length_is_refused():
    with pytest.raises(ValueError, match="at least 20"):
        simulate(frame(*long_setup()), 19, FREE)


# ----------------------------------------------------------------------------- the stop


def test_the_stop_never_moves():
    # Long at 110, stop 90. The price runs to 150 and ATR grows; a low of 92 does nothing, a low of 89 fills at 90.
    df = frame(
        *long_setup(),
        quiet(21, 110.0),
        bar4(22, 110.0, 150.0, 110.0, 150.0),
        quiet(23, 150.0),
        bar4(24, 150.0, 150.0, 92.0, 150.0),
        bar4(25, 150.0, 150.0, 89.0, 150.0),
    )
    res = simulate(df, 20, FREE)
    assert res.entry_ts == (at(21),)  # and no second entry during the run
    (t,) = res.trades
    assert (t.stop, t.exit_price, t.exit_ts, t.exit_reason) == (90.0, 90.0, at(25, 2), "STOP")
    assert t.pnl == pytest.approx(-200.0) and t.r_multiple == pytest.approx(-1.0)


def test_a_short_stop_fills_on_the_high():
    # Short at 90, stop 110: a high of 111 in hour 1 of bar 22.
    res = simulate(frame(*short_setup(), quiet(21, 90.0), bar4(22, 90.0, 111.0, 90.0, 90.0)), 20, FREE)
    (t,) = res.trades
    assert (t.exit_price, t.exit_ts, t.exit_reason) == (110.0, at(22, 1), "STOP")
    assert t.pnl == pytest.approx(-200.0)


def test_the_stop_is_checked_on_the_entry_bar_too():
    # The entry hour itself has a low of 85: in at 110 at the open, out at 90 inside the same hour.
    entry_bar = with_hour(quiet(21, 110.0), 0, 110.0, 110.0, 85.0, 110.0)
    (t,) = simulate(frame(*long_setup(), entry_bar), 20, FREE).trades
    assert (t.entry_ts, t.exit_ts, t.exit_price, t.exit_reason) == (at(21), at(21), 90.0, "STOP")


def test_an_open_beyond_the_stop_fills_at_the_open_with_slippage():
    # With G's costs: fill 110.055, stop 90.055, 997 contracts. Hour 1 of bar 22 opens at 80: 80 x 0.9995 = 79.96.
    gap = with_hour(quiet(22, 110.0), 1, 80.0, 80.0, 80.0, 80.0)
    res = simulate(frame(*long_setup(), quiet(21, 110.0), gap), 20, COSTS)
    t = res.trades[0]
    assert (t.contracts, t.exit_ts, t.exit_reason) == (997, at(22, 1), "STOP")
    assert t.stop == pytest.approx(90.055) and t.exit_price == pytest.approx(79.96)


def test_the_stop_wins_when_it_shares_a_bar_with_the_signal():
    # Bar 25's last hour: low 89 (stop 90) and close 91, below both channels (95). The stop fills at 90 inside that hour, not
    # at the next open as a flip, and the close then enters short from flat. True range 115 - 89 = 26: ATR = 10.8, stop
    # 92 + 21.6. Cash 9,800; 196 / 21.6 = 9.07 BTC = 907 contracts.
    df = frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 25)],
               bar4(25, 110.0, 115.0, 89.0, 91.0, low_hour=3), quiet(26, 92.0))
    res = simulate(df, 20, FREE)
    first, second = res.trades
    assert (first.exit_price, first.exit_ts, first.exit_reason) == (90.0, at(25, 3), "STOP")
    assert (second.entry_ts, second.direction, second.entry_price, second.contracts) == (at(26), -1, 92.0, 907)
    assert second.stop == pytest.approx(113.6)
    check_consistent(res)


# ----------------------------------------------------------------------------- costs


def test_long_funding_is_an_hourly_amount_on_the_close():
    # 10 BTC long. Hour 0 closes at 110, hour 1 at 120, hours 2 and 3 at 110. Long funding: notional x 0.10 / 8760 an hour.
    bar21 = with_hour(flat(21, 110.0), 1, 110.0, 120.0, 110.0, 120.0)
    res = simulate(frame(*long_setup(), bar21), 20, FUNDING_ONLY)
    hour = {p.ts: p.equity for p in res.equity}
    assert hour[at(21, 0)] == pytest.approx(10_000.0 - 1100.0 * 0.10 / 8760)
    assert hour[at(21, 1)] == pytest.approx(10_000.0 + 100.0 - (1100.0 + 1200.0) * 0.10 / 8760)
    total = (3 * 1100.0 + 1200.0) * 0.10 / 8760
    (t,) = res.trades
    assert t.funding == pytest.approx(total) and t.pnl == pytest.approx(-total)
    assert res.equity[-1].equity == pytest.approx(10_000.0 - total)


def test_a_short_pays_and_receives_no_funding():
    res = simulate(frame(*short_setup(), flat(21, 90.0)), 20, FUNDING_ONLY)
    (t,) = res.trades
    assert (t.direction, t.contracts) == (-1, 1000)
    assert t.funding == 0.0 and t.pnl == 0.0
    assert {p.equity for p in res.equity} == {10_000.0}


def test_a_whole_long_trade_with_g_s_costs():
    # Fill 110.055, stop 90.055, 997 contracts = 9.97 BTC. Exit at 101 x 0.9995 = 100.9495. Funding on 44 closes, bars 21-31:
    # 43 at 110 and the last at 100. No funding in the hour of the exit.
    df = frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 31)], bar4(31, 110.0, 110.0, 100.0, 100.0), quiet(32, 101.0))
    res = simulate(df, 20, COSTS)
    (t,) = res.trades
    fee_in = FEE * 110.055 * 9.97  # 1.250863
    fee_out = FEE * 100.9495 * 9.97  # 1.147372
    funding = (43 * 110.0 + 100.0) * 9.97 * 0.10 / 8760  # 0.549717
    pnl = (100.9495 - 110.055) * 9.97 - fee_in - fee_out - funding  # -90.781835 - 2.398235 - 0.549717
    assert t.contracts == 997 and t.exit_ts == at(32)
    assert t.entry_price == pytest.approx(110.055) and t.exit_price == pytest.approx(100.9495)
    assert t.fees == pytest.approx(fee_in + fee_out) and t.funding == pytest.approx(funding)
    assert t.pnl == pytest.approx(pnl) and t.pnl == pytest.approx(-93.729787, abs=1e-5)
    assert t.r_multiple == pytest.approx(pnl / (20.0 * 9.97))
    assert res.equity[-1].equity == pytest.approx(10_000.0 + pnl)


def test_a_whole_short_trade_with_g_s_costs_stopped_out():
    # Short signal, bar 21 opens at 90. A sell slips down: fill 90 x 0.9995 = 89.955. The stop is 2 x ATR (10) above the FILL,
    # not above the open: 109.955. size_contracts: 109.955 - 90 = 19.955, plus 0.0005 x (90 + 109.955) = 0.0999775, so
    # 20.0549775; 200 / 20.0549775 = 9.9726 BTC = 997 contracts. Bar 22 hour 1 has a high of 111: the stop is touched and the
    # buy-back slips up, 109.955 x 1.0005 = 110.0099775. A short has no funding.
    df = frame(*short_setup(), quiet(21, 90.0), bar4(22, 90.0, 111.0, 90.0, 90.0))
    res = simulate(df, 20, COSTS)
    (t,) = res.trades
    assert (t.direction, t.contracts, t.entry_ts) == (-1, 997, at(21))
    assert t.entry_price == pytest.approx(89.955) and t.stop == pytest.approx(109.955)
    assert (t.exit_ts, t.exit_reason) == (at(22, 1), "STOP") and t.exit_price == pytest.approx(110.0099775)
    fee_in = FEE * 89.955 * 9.97  # 1.022411
    fee_out = FEE * 110.0099775 * 9.97  # 1.250351
    gross = -(110.0099775 - 89.955) * 9.97  # -20.0549775 x 9.97 = -199.948126
    assert t.funding == 0.0
    assert t.fees == pytest.approx(fee_in + fee_out)
    assert t.pnl == pytest.approx(gross - fee_in - fee_out) and t.pnl == pytest.approx(-202.220888, abs=1e-5)
    assert res.equity[-1].equity == pytest.approx(10_000.0 + t.pnl)
    check_consistent(res)


def test_a_short_open_beyond_the_stop_fills_at_the_open_with_slippage():
    # Same short: fill 89.955, stop 109.955, 997 contracts. Hour 1 of bar 22 opens at 115, above the stop: the buy-back is at
    # the open slipped up, 115 x 1.0005 = 115.0575, not at the stop's 110.0099775.
    gap = with_hour(quiet(22, 90.0), 1, 115.0, 115.0, 115.0, 115.0)
    res = simulate(frame(*short_setup(), quiet(21, 90.0), gap), 20, COSTS)
    (t,) = res.trades
    assert (t.contracts, t.exit_ts, t.exit_reason) == (997, at(22, 1), "STOP")
    assert t.stop == pytest.approx(109.955) and t.exit_price == pytest.approx(115.0575)
    gross = -(115.0575 - 89.955) * 9.97  # -250.271925
    fees = FEE * 89.955 * 9.97 + FEE * 115.0575 * 9.97  # 1.022411 + 1.307721
    assert t.pnl == pytest.approx(gross - fees) and t.pnl == pytest.approx(-252.602057, abs=1e-5)


def test_equity_has_one_point_per_bar():
    df = flip_path()
    res = simulate(df, 20, FREE)
    assert [p.ts for p in res.equity] == df["ts"].tolist()


# ----------------------------------------------------------------------------- the Friday calendar

FRIDAY_CLOSED = at(161, 2)  # Fri 2017-01-27 22:00 UTC = 17:00 in New York (EST): hour 2 of bar 161


def test_a_stop_crossed_in_the_halt_fills_at_the_next_tradable_open():
    assert FRIDAY_CLOSED == T0 + 26 * 86_400 + 22 * H
    assert futures_closed(FRIDAY_CLOSED) and not futures_closed(FRIDAY_CLOSED + H)
    friday = with_hour(with_hour(flat(161, 110.0), 2, 110.0, 110.0, 85.0, 110.0), 3, 95.0, 95.0, 95.0, 95.0)
    res = simulate(frame(*long_setup(), *[flat(i, 110.0) for i in range(21, 161)], friday), 20, FREE)
    (t,) = res.trades
    # The open, 95, is above the stop of 90, but the stop was crossed during the halt: it fills there, not at 90.
    assert (t.entry_ts, t.exit_ts, t.exit_price, t.exit_reason) == (at(21), FRIDAY_CLOSED + H, 95.0, "STOP")


def test_long_funding_runs_through_the_halt():
    df = frame(*long_setup(), *[flat(i, 110.0) for i in range(21, 162)])
    hour = {p.ts: p.equity for p in simulate(df, 20, FUNDING_ONLY).equity}
    assert hour[FRIDAY_CLOSED] - hour[FRIDAY_CLOSED - H] == pytest.approx(-1100.0 * 0.10 / 8760)


def test_on_the_real_calendar_a_summer_friday_entry_waits_for_the_end_of_the_blackout():
    """In winter (EST) the blackout, Fri 21:00-23:00 UTC, holds no 4h boundary. In summer (EDT) it is Fri 20:00-22:00 UTC:
    a signal on the bar that closes at 20:00 UTC cannot fill at 20:00 (blackout) or 21:00 (blackout and halt); it fills at
    22:00. The path is the usual one moved by 896 4h bars so that bar 21 starts on Fri 2017-06-02 20:00 UTC."""
    shift = 896 * 14_400
    df = frame(*long_setup(), quiet(21, 110.0))
    df["ts"] += shift
    fri = at(21) + shift
    assert fri == T0 + 152 * 86_400 + 20 * H  # Fri 2017-06-02 20:00 UTC = 16:00 in New York (EDT)
    assert entry_blackout(fri) and entry_blackout(fri + H) and futures_closed(fri + H) and not entry_blackout(fri + 2 * H)
    (t,) = simulate(df, 20, FREE).trades
    assert (t.entry_ts, t.entry_price, t.stop) == (fri + 2 * H, 110.0, 90.0)


def test_an_entry_waits_for_the_next_open_after_a_halt(monkeypatch):
    halted = at(21)
    monkeypatch.setattr(engine, "futures_closed", lambda ts: ts == halted)
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts == halted)
    bar21 = with_hour(quiet(21, 110.0), 1, 111.0, 111.0, 111.0, 111.0)
    (t,) = simulate(frame(*long_setup(), bar21), 20, FREE).trades
    assert (t.entry_ts, t.entry_price, t.stop) == (at(21, 1), 111.0, 91.0)


def test_a_blackout_delays_the_entry_of_a_flip_but_not_its_exit(monkeypatch):
    blackout = at(26)
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts == blackout)
    first, second = simulate(flip_path(), 20, FREE).trades
    assert (first.exit_ts, first.exit_reason) == (blackout, "FLIP")
    assert second.entry_ts == blackout + H


def test_a_halt_delays_both_sides_of_a_flip(monkeypatch):
    halted = at(26)
    monkeypatch.setattr(engine, "futures_closed", lambda ts: ts == halted)
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts == halted)
    first, second = simulate(flip_path(), 20, FREE).trades
    assert first.exit_ts == second.entry_ts == halted + H


def test_a_waiting_entry_is_not_decided_again_and_fills_as_ordered(monkeypatch):
    # The long ordered at bar 20's close waits through all of bar 21 and the first hour of bar 22. Bar 21 closes at 91, below
    # the 20-bar low of 95: from flat that would be a short signal, but an order is waiting, so nothing is decided. The long
    # then fills at 92 with the ATR of bar 20 (10): stop 72.
    waiting = {at(21, k) for k in range(4)} | {at(22, 0)}
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts in waiting)
    df = frame(*long_setup(), bar4(21, 110.0, 110.0, 91.0, 91.0), quiet(22, 92.0))
    res = simulate(df, 20, FREE)
    (t,) = res.trades
    assert (t.direction, t.entry_ts, t.entry_price, t.stop) == (1, at(22, 1), 92.0, 72.0)
    assert res.entry_ts == (at(22, 1),)


# ----------------------------------------------------------------------------- the loss limit (stage 3)

BIG = RiskProfile("big", 0.5, 30.0)  # 50% of 10,000 over a stop 20 away: 250 BTC = 25,000 contracts


def _drop(close: float) -> list[dict]:
    """Bar 22 whose first hour falls to ``close`` and stays there (never below 98, so the stop at 90 is not touched)."""
    return with_hour(flat(22, close), 0, 110.0, 110.0, close, close)


def test_a_drawdown_of_exactly_30_percent_closes_at_the_next_open_and_nothing_enters_again():
    # 250 BTC long at 110. Bar 22's first hour closes at 98: 10,000 - 12 x 250 = 7,000, exactly 30% below the peak of 10,000.
    # The position leaves at the next open, 98: -3,000. Bar 24 then closes at 150, far above the channel: no entry.
    df = frame(*long_setup(), flat(21, 110.0), _drop(98.0), flat(23, 98.0), bar4(24, 98.0, 150.0, 98.0, 150.0), flat(25, 150.0))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    (t,) = res.trades
    assert (t.contracts, t.entry_ts) == (25_000, at(21))
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(22, 1), 98.0, "HALT")
    assert res.halted_ts == at(22, 0)
    assert res.entry_ts == (at(21),)
    assert res.equity[-1].equity == pytest.approx(7_000.0)
    free = simulate(df, 20, FREE, BIG)  # non-vacuity: without the limit the long is still there at bar 24's close of 150
    assert free.halted_ts is None and free.trades[-1].exit_reason == "END" and free.equity[-1].equity > 10_000.0


def test_a_drawdown_just_under_30_percent_does_not_stop_the_run():
    # A close of 98.1: 10,000 - 11.9 x 250 = 7,025, 29.75% down.
    df = frame(*long_setup(), flat(21, 110.0), _drop(98.1), flat(23, 98.1))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    assert res.halted_ts is None and res.trades[-1].exit_reason == "END"


def test_the_drawdown_is_measured_from_the_peak_not_from_the_start():
    # The long first gains: bar 22 closes at 130, equity 10,000 + 20 x 250 = 15,000. Bar 23's first hour closes at 112:
    # 10,500, exactly 30% below 15,000 and still above the start.
    bar23 = with_hour(flat(23, 112.0), 0, 130.0, 130.0, 112.0, 112.0)
    df = frame(*long_setup(), flat(21, 110.0), bar4(22, 110.0, 130.0, 110.0, 130.0), bar23, flat(24, 112.0))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    assert res.halted_ts == at(23, 0)
    (t,) = res.trades
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(23, 1), 112.0, "HALT")


def test_the_loss_limit_drops_the_entry_of_a_flip():
    # Bar 22's last hour closes at 91 with a low of 91: below both channels (a flip) and 10,000 - 19 x 250 = 5,250 (47.5%
    # down). The long leaves at the next open as HALT and the short of the flip never enters.
    bar22 = with_hour(flat(22, 110.0), 3, 110.0, 110.0, 91.0, 91.0)
    df = frame(*long_setup(), flat(21, 110.0), bar22, flat(23, 91.0))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    (t,) = res.trades
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(23), 91.0, "HALT")
    assert res.entry_ts == (at(21),)
    free = simulate(df, 20, FREE, BIG)  # non-vacuity: without the limit it is a flip
    assert [x.exit_reason for x in free.trades] == ["FLIP", "END"]


def test_the_exit_of_the_loss_limit_waits_for_a_tradable_open(monkeypatch):
    halted = at(22, 1)
    monkeypatch.setattr(engine, "futures_closed", lambda ts: ts == halted)
    df = frame(*long_setup(), flat(21, 110.0), _drop(98.0), flat(23, 98.0))
    (t,) = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD).trades
    assert (t.exit_ts, t.exit_reason) == (at(22, 2), "HALT")


# ----------------------------------------------------------------------------- start_ts (stage 3's warm-up)


def test_bars_before_start_ts_feed_the_channel_and_the_atr_but_not_the_run():
    # The run starts at bar 21. Bar 21 closes at 109 above the channel of bars 1-20 (105): the long fills at bar 22's open.
    df = frame(*base(), quiet(20, 100.0), bar4(21, 100.0, 110.0, 100.0, 109.0), quiet(22, 110.0))
    res = simulate(df, 20, FREE, start_ts=at(21))
    assert [p.ts for p in res.equity] == [at(21, k) for k in range(4)] + [at(22, k) for k in range(4)]
    (t,) = res.trades
    assert (t.entry_ts, t.entry_price, t.stop, t.contracts) == (at(22), 110.0, 90.0, 1000)


def test_a_signal_before_start_ts_is_not_carried_into_the_run():
    # Bar 20's close is a long signal, but the run starts at bar 21: nothing was decided at bar 20, so nothing fills.
    df = frame(*long_setup(), quiet(21, 110.0), quiet(22, 110.0))
    assert simulate(df, 20, FREE).entry_ts == (at(21),)  # non-vacuity
    assert simulate(df, 20, FREE, start_ts=at(21)).entry_ts == ()
