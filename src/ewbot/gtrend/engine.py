"""Strategy G's 1h simulation (Plan 9 spec 2): one position at a time, decided at the UTC 4h close, filled on 1h opens.

Order inside one 1h bar, the same as strategy E's engine and A's PaperBroker:
  0. Friday halt (futures_closed): nothing fills; a stop crossed during the halt fills at the next tradable open.
  1. Pending exit at the open, then the pending entry at the same open. An entry also waits out entry_blackout. The entry
     is sized here: its stop is 2 x ATR from the fill price and never moves. An order that sizes to 0 contracts is dropped.
  2. Gap: the open is at or beyond the stop (or the stop was crossed during the halt) -> fill at the open.
  3. Intrabar: the stop is touched -> fill at the stop. Prices slip against the position in both cases.
  4. Funding for the hour on a LONG still open at the close (mark = close), during the halt too. A short pays and receives
     nothing (spec 2: costs).
  5. On a 4h bar's last hour, unless it is the last bar: the decision, after the stop, so the stop wins on one bar. No
     decision while an exit or an entry is pending.
  6. Last bar: any position closes at the close; a decision there could not fill.
  7. One equity point per bar, marked at the close.

The loss limit (``halt_dd``, stage 3 only): when the equity at a 1h close is ``halt_dd`` or more below its peak, the position
is closed at the next tradable open (reason HALT), a pending entry is dropped and nothing enters until the end. Stages 1 and
2 run with ``halt_dd=None``. ``start_ts`` keeps earlier bars for the channels and the ATR only: the run itself starts flat at
the first bar at or after it. ``trades`` and ``equity`` are for the tests and stages 2 and 3; the entry count reads
``entry_ts`` only."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ewbot.config import CostParams, RiskProfile
from ewbot.data.candles import entry_blackout, fill_gaps, futures_closed, to_bars
from ewbot.execution.costs import fee, funding_per_hour, slip
from ewbot.gtrend.config import ATR_BARS, ATR_STOP_MULT, COSTS, INITIAL_EQUITY, RISK
from ewbot.gtrend.rules import Levels, decide, levels
from ewbot.risk.sizing import size_contracts
from ewbot.types import Bar


@dataclass(frozen=True, slots=True)
class EquityPoint:
    ts: int
    equity: float


@dataclass(frozen=True, slots=True)
class Trade:
    entry_ts: int
    exit_ts: int
    direction: int
    contracts: int
    entry_price: float
    exit_price: float
    stop: float
    pnl: float  # after fees and funding
    fees: float
    funding: float  # >0 = paid; always 0 for a short
    exit_reason: str  # "STOP" | "EXIT" | "FLIP" | "HALT" | "END"
    r_multiple: float  # pnl / (|entry_price - stop| x BTC held)


@dataclass(frozen=True, slots=True)
class SimResult:
    entry_ts: tuple[int, ...]  # every filled entry; a size of 0 fills nothing
    trades: tuple[Trade, ...]
    equity: tuple[EquityPoint, ...]  # one per 1h bar
    skipped: int  # orders dropped because they sized to 0 contracts
    halted_ts: int | None  # the bar whose close tripped the loss limit


@dataclass(slots=True)
class _Position:
    direction: int
    contracts: int
    entry_ts: int
    entry_price: float
    stop: float
    fees: float
    funding: float = 0.0
    stop_crossed_in_halt: bool = False


class _Simulation:
    def __init__(self, lv: dict[int, Levels], costs: CostParams, risk: RiskProfile, equity0: float,
                 halt_dd: float | None) -> None:
        self.levels = lv
        self.costs = costs
        self.risk = risk
        self.cash = float(equity0)
        self.halt_dd = halt_dd
        self.peak = float(equity0)
        self.halted_ts: int | None = None
        self.pos: _Position | None = None
        self.exit_reason: str | None = None  # a pending exit at the next open
        self.entry_order: tuple[int, float] | None = None  # (side, ATR of the signal bar): a pending entry
        self.entry_ts: list[int] = []
        self.trades: list[Trade] = []
        self.equity: list[EquityPoint] = []
        self.skipped = 0

    def run(self, bars: list[Bar]) -> SimResult:
        last = len(bars) - 1
        for i, bar in enumerate(bars):
            self._fills(bar)
            self._funding(bar)
            if i == last:
                if self.pos is not None:
                    self._close(bar.ts, slip(bar.close, -self.pos.direction, self.costs), "END")
            elif self.halted_ts is None:
                self._decide(bar)
            value = self._mark(bar.close)
            self.equity.append(EquityPoint(bar.ts, value))
            if i != last:
                self._loss_limit(bar.ts, value)
        return SimResult(tuple(self.entry_ts), tuple(self.trades), tuple(self.equity), self.skipped, self.halted_ts)

    def _fills(self, bar: Bar) -> None:
        if futures_closed(bar.ts):
            if self.pos is not None and self._touched(self.pos, bar):
                self.pos.stop_crossed_in_halt = True
            return
        if self.exit_reason is not None:
            reason, self.exit_reason = self.exit_reason, None
            if self.pos is not None:
                self._close(bar.ts, slip(bar.open, -self.pos.direction, self.costs), reason)
        if self.entry_order is not None and self.pos is None and not entry_blackout(bar.ts):
            self._open(bar)
        pos = self.pos
        if pos is None:
            return
        d = pos.direction
        if pos.stop_crossed_in_halt or d * (bar.open - pos.stop) <= 0:
            self._close(bar.ts, slip(bar.open, -d, self.costs), "STOP")
        elif self._touched(pos, bar):
            self._close(bar.ts, slip(pos.stop, -d, self.costs), "STOP")

    @staticmethod
    def _touched(pos: _Position, bar: Bar) -> bool:
        return bar.low <= pos.stop if pos.direction == 1 else bar.high >= pos.stop

    def _open(self, bar: Bar) -> None:
        assert self.entry_order is not None
        d, atr = self.entry_order
        self.entry_order = None
        price = slip(bar.open, d, self.costs)
        stop = price - d * ATR_STOP_MULT * atr
        # flat here, so cash is the equity; size_contracts adds the slippage of both fills to bar.open - stop
        contracts = size_contracts(self.cash, bar.open, stop, d, self.risk, 1.0, self.costs)
        if contracts == 0:
            self.skipped += 1
            return
        f = fee(price, contracts, self.costs)
        self.cash -= f
        self.pos = _Position(d, contracts, bar.ts, price, stop, f)
        self.entry_ts.append(bar.ts)

    def _close(self, ts: int, price: float, reason: str) -> None:
        pos = self.pos
        assert pos is not None
        btc = pos.contracts * self.costs.contract_size
        realized = pos.direction * (price - pos.entry_price) * btc
        f = fee(price, pos.contracts, self.costs)
        self.cash += realized - f
        fees = pos.fees + f
        pnl = realized - fees - pos.funding
        self.trades.append(
            Trade(pos.entry_ts, ts, pos.direction, pos.contracts, pos.entry_price, price, pos.stop, pnl, fees, pos.funding,
                  reason, pnl / (abs(pos.entry_price - pos.stop) * btc))
        )
        self.pos = None

    def _funding(self, bar: Bar) -> None:
        if self.pos is not None and self.pos.direction == 1:
            cost = funding_per_hour(bar.close, self.pos.contracts, 1, self.costs)
            self.cash -= cost
            self.pos.funding += cost

    def _decide(self, bar: Bar) -> None:
        lv = self.levels.get(bar.ts)
        if lv is None or self.exit_reason is not None or self.entry_order is not None:
            return
        leave, side = decide(0 if self.pos is None else self.pos.direction, lv)
        if leave:
            self.exit_reason = "FLIP" if side else "EXIT"
        if side:
            self.entry_order = (side, lv.atr)

    def _loss_limit(self, ts: int, value: float) -> None:
        if self.halt_dd is None or self.halted_ts is not None:
            return
        self.peak = max(self.peak, value)
        if self.peak - value >= self.halt_dd * self.peak:
            self.halted_ts = ts
            self.entry_order = None
            if self.pos is not None:
                self.exit_reason = "HALT"

    def _mark(self, close: float) -> float:
        pos = self.pos
        if pos is None:
            return self.cash
        return self.cash + pos.direction * (close - pos.entry_price) * pos.contracts * self.costs.contract_size


def simulate(
    df1h: pd.DataFrame,
    n: int,
    costs: CostParams = COSTS,
    risk: RiskProfile = RISK,
    equity0: float = INITIAL_EQUITY,
    *,
    halt_dd: float | None = None,
    start_ts: int | None = None,
) -> SimResult:
    """One run of candidate ``n``. Holes become flat synthetic bars (A's fill_gaps), in the 4h bars too. The channels and
    the ATR use every bar of ``df1h``; the run covers the bars at or after ``start_ts`` (all of them when it is None)."""
    if n < ATR_BARS:
        raise ValueError(f"n must be at least {ATR_BARS}, so that ATR exists when the channel does, got {n}")
    df = fill_gaps(df1h)
    lv = levels(df, n)
    run = df if start_ts is None else df[df["ts"] >= start_ts]
    return _Simulation(lv, costs, risk, equity0, halt_dd).run(to_bars(run))
