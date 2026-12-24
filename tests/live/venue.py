"""VenueSim: a SimExchange that answers like the real venue where it was measured (2026-11-06, the first test trade) and,
by parameter, like it might where it was not: queued cancels, late reads, another refusal code. Every call takes time, so
a wait or an extra request shows in the clock, and the venue itself records when the position had no full stop (`gaps`:
at every change, so a gap inside one tick is measured as well).

Measured or documented, on by default:
  - `close_lag`: close_position answers 404 "no positions found" this long after the entry (and when flat);
  - `conflict`: a close is refused when its size and the resting brackets exceed the position;
  - `overlap`: the code a bracket is refused with when the resting brackets and it exceed the position (None: allowed);
  - `fee_rate`: of the notional, per side; `margin`: an entry above the equity at the overnight rate is refused.
Not measured, off by default (seconds):
  - `read_lag`: the position is shown as it was that long ago;
  - `bracket_lag`: a bracket is refused that long after the entry, the position not seen yet;
  - `order_lag`: a bracket's fill shows in the orders that long after it shows in the position;
  - `cancel_lag`: a cancelled bracket rests as CANCEL_QUEUED that long: it still counts against the position and may
    still fill, but is not counted as protection."""

from __future__ import annotations

import dataclasses
from collections import Counter
from typing import Any, Sequence

from ewbot.live.exchange import SESSION_OPEN, Balance, ExchangeError, Order, PlaceResult, Position
from ewbot.live.executor import CANCEL_QUEUED
from ewbot.live.sim import SimExchange, SimOrder
from tests.live.helpers import NOT_FOUND

EXCEEDS_POSITION = "PREVIEW_BRACKET_ORDER_SIZE_EXCEEDS_POSITION"  # a bracket on a flat account (2026-10-05)
EXCEEDS_BRACKETED = "PREVIEW_ORDER_SIZE_EXCEEDS_BRACKETED_POSITION"  # a close beside a resting bracket (2026-11-06)


class VenueSim(SimExchange):
    """`clock` must have `sleep` (tests.live.helpers.Clock): every call advances it by `latency`."""

    def __init__(self, *args: Any, latency: float = 0.2, close_lag: float = 1.7, conflict: bool = True,
                 overlap: str | None = EXCEEDS_POSITION, read_lag: float = 0.0, bracket_lag: float = 0.0,
                 order_lag: float = 0.0, cancel_lag: float = 0.0, fee_rate: float = 0.00114, margin: bool = True,
                 **kw: Any) -> None:
        super().__init__(*args, **kw)
        self.latency, self.close_lag, self.conflict, self.overlap = latency, close_lag, conflict, overlap
        self.read_lag, self.bracket_lag, self.order_lag, self.cancel_lag = read_lag, bracket_lag, order_lag, cancel_lag
        self.fee_rate, self.margin = fee_rate, margin
        self.opened = float("-inf")  # when the position was opened
        self.shown: list[tuple[float, Position | None]] = [(float("-inf"), None)]  # the position since when
        self.leaving: dict[str, float] = {}  # order id -> when its queued cancel takes effect
        self.gaps: list[tuple[float, float]] = []  # [from, to): the resting stops did not cover the position
        self.bare_since: float | None = None
        self.refusals: Counter[str] = Counter()
        self._entered = False  # the running call already took its latency and its injected fault

    # ------------------------------------------------------------------ coverage
    def uncovered(self) -> int:
        """Contracts no working stop covers now."""
        if self.pos is None:
            return 0
        working = sum(o.size - o.filled for o in self.orders.values()
                      if o.kind == "BRACKET" and o.status == "OPEN" and o.order_id not in self.leaving
                      and o.stop_price is not None and o.side == -self.pos.side)
        return max(self.pos.contracts - working, 0)

    def max_gap(self, since: float = float("-inf")) -> float:
        """The longest time without a full stop among the gaps that began at or after `since` (one still open too)."""
        gaps = self.gaps + ([] if self.bare_since is None else [(self.bare_since, self.clock())])
        return max((b - a for a, b in gaps if a >= since), default=0.0)

    def _record(self) -> None:
        now = self.clock()
        if self.pos != self.shown[-1][1]:
            self.shown.append((now, self.pos))
        bare = self.uncovered() > 0
        if bare and self.bare_since is None:
            self.bare_since = now
        elif not bare and self.bare_since is not None:
            self.gaps.append((self.bare_since, now))
            self.bare_since = None

    # ------------------------------------------------------------------ plumbing
    def _fault(self, method: str) -> None:
        if self._entered:  # the SimExchange method behind an override
            self._entered = False
            return
        self.clock.sleep(self.latency)  # type: ignore[attr-defined]
        self._leave()
        super()._fault(method)

    def _behind(self) -> None:
        """The next SimExchange method belongs to the call that already went through `_fault`."""
        self._entered = True

    def _leave(self) -> None:
        for oid in [oid for oid, at in self.leaving.items() if self.clock() >= at]:
            del self.leaving[oid]
            if self.orders[oid].status == CANCEL_QUEUED:
                self.orders[oid].status = "CANCELLED"

    def _resting(self) -> int:
        """Contracts the brackets on the book would close, those whose cancel is queued included."""
        return sum(o.size - o.filled for o in self.orders.values()
                   if o.kind == "BRACKET" and o.status in ("OPEN", CANCEL_QUEUED))

    def _refuse(self, client_order_id: str, code: str) -> PlaceResult:
        self.refusals[code] += 1
        return PlaceResult(client_order_id, None, False, code)

    def _known(self, client_order_id: str) -> bool:
        return any(o.client_order_id == client_order_id for o in self.orders.values())

    def _fill(self, o: SimOrder, qty: int, price: float) -> None:
        if self.pos is None:
            self.opened = self.clock()
        self.fee_per_contract = self.fee_rate * price * self.spec.contract_size
        super()._fill(o, qty, price)
        self._record()

    def _match(self) -> list[dict]:
        self._leave()
        for oid in self.leaving:  # a queued cancel: the order may still fill
            if self.orders[oid].status == CANCEL_QUEUED:
                self.orders[oid].status = "OPEN"
        fills = super()._match()
        for oid in self.leaving:
            if self.orders[oid].status == "OPEN":
                self.orders[oid].status = CANCEL_QUEUED
        self._record()
        return fills

    # ------------------------------------------------------------------ reads
    def position(self) -> Position | None:
        self._fault("position")
        at = self.clock() - self.read_lag
        return next(p for since, p in reversed(self.shown) if since <= at)

    def _late(self, o: SimOrder) -> Order:
        """The order as the reads show it: a bracket's fills of the last `order_lag` seconds are missing."""
        view = o.view()
        late = [f for f in self.fills if f["order_id"] == o.order_id and f["ts"] > self.clock() - self.order_lag]
        if o.kind != "BRACKET" or not late:
            return view
        filled = o.filled - sum(f["size"] for f in late)
        value = o.fill_value - sum(f["size"] * f["price"] for f in late)
        return dataclasses.replace(view, filled=filled, fee=o.fees - sum(f["fee"] for f in late),
                                   avg_fill_price=value / filled if filled else None,
                                   status="OPEN" if o.status == "FILLED" else o.status)

    def open_orders(self) -> list[Order]:
        self._fault("open_orders")
        return [v for v in map(self._late, self.orders.values()) if v.is_open]

    def get_order(self, order_id: str) -> Order:
        self._fault("get_order")
        if order_id not in self.orders:
            raise ExchangeError(f"unknown order {order_id}")
        return self._late(self.orders[order_id])

    # ------------------------------------------------------------------ writes
    def _equity(self) -> float:
        self._behind()
        balance: Balance = super().balance()
        return balance.equity

    def place_market(self, client_order_id: str, side: int, size: int) -> PlaceResult:
        self._fault("place_market")
        adds = self.pos is None or self.pos.side == side
        needed = size * self.spec.contract_size * self.fut_price * self.spec.margin_rate(side, True)
        if self.margin and adds and not self._known(client_order_id) and needed > self._equity():
            return self._refuse(client_order_id, "PREVIEW_INSUFFICIENT_FUNDS_FOR_FUTURES")
        self._behind()
        return super().place_market(client_order_id, side, size)

    def place_bracket(self, client_order_id: str, side: int, size: int, limit_price: float,
                      stop_price: float) -> PlaceResult:
        self._fault("place_bracket")
        if not self._known(client_order_id):
            if self.pos is None or self.clock() - self.opened < self.bracket_lag:
                return self._refuse(client_order_id, EXCEEDS_POSITION)
            if self.overlap is not None and self._resting() + size > self.pos.contracts:
                return self._refuse(client_order_id, self.overlap)
        self._behind()
        return super().place_bracket(client_order_id, side, size, limit_price, stop_price)

    def cancel(self, order_ids: Sequence[str]) -> None:
        self._fault("cancel")
        working = [oid for oid in order_ids if oid in self.orders and self.orders[oid].status == "OPEN"]
        self._behind()
        try:
            super().cancel(order_ids)
        finally:
            if self.cancel_lag > 0:
                for oid in working:
                    self.orders[oid].status = CANCEL_QUEUED
                    self.leaving[oid] = self.clock() + self.cancel_lag
            self._record()

    def close_position(self, client_order_id: str, size: int | None = None) -> PlaceResult:
        self._fault("close_position")
        if self.session_state == SESSION_OPEN and not self._known(client_order_id):
            if self.pos is None or self.clock() - self.opened < self.close_lag:
                self.refusals["NOT_FOUND"] += 1
                raise ExchangeError(NOT_FOUND)
            if self.conflict and self._resting() + (size or self.pos.contracts) > self.pos.contracts:
                return self._refuse(client_order_id, EXCEEDS_BRACKETED)
        self._behind()
        return super().close_position(client_order_id, size)
