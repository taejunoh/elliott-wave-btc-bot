"""Coinbase as it may behave where nothing was measured before the first two-leg trade (tests/live/venue.py): the code it
refuses an overlapping bracket with (F1), a cancel that stays queued (F2), a stale bracket on a venue that refuses overlap
(F3) and a TP1 fill the position shows before the orders do (F4). Found by the rehearsal of 2026-12-23.

The walks replay the synthetic TP1 + TP2 trade of test_parity (a trailed stop, TP1, break-even, TP2) in FULL with 2 and 3
contracts, the clock dense around every change; the gaps are the venue's own record of the time without a full stop."""

from __future__ import annotations

import dataclasses
from collections import Counter

import pytest

from ewbot.live import executor as live_executor
from ewbot.live.exchange import PlaceResult, Unavailable
from ewbot.live.executor import CLEAR_TIMEOUT_S, Executor
from ewbot.live.reconcile import Enter, Leg, Protect, Reduce, desired_legs, observe, plan
from ewbot.live.stage import paused
from ewbot.types import H1
from tests.live.harness import Harness
from tests.live.helpers import T0, Clock, ctx, entry, journal, position, target
from tests.live.venue import EXCEEDS_BRACKETED, EXCEEDS_POSITION, VenueSim
from tests.paper.helpers import ts

START, END = ts("2024-03-13 20:00"), ts("2024-03-16 21:00")  # test_parity's tp1_tp2 walk
LAG = 1.5  # seconds a cancel stays queued
WRONG = ("UNEXPLAINED_REDUCTION", "INCIDENT", "BRACKET_FAILED", "CLOSE_FAILED", "REDUCE_FAILED", "ORDER_UNRESOLVED",
         "UNPROTECTED_60S", "EXCESS_POSITION", "ADOPTED", "CANCEL_FAILED", "ACTION_ERROR", "LOOP_ERROR", "POLL_ERROR")


# ---------------------------------------------------------------------------------------------------- the walk
def state(hs: Harness) -> tuple:  # type: ignore[type-arg]
    ex = hs.ex
    return (ex.pos, len(ex.orders), sum(o.status == "OPEN" for o in ex.orders.values()), len(hs.journal.events()))


def step(hs: Harness, at: float, price: float) -> None:
    """The price moves, a poll 1 s later; when anything changed, ticks one second apart, then every 10 s until two polls
    change nothing."""
    before = state(hs)
    hs.clock.now = max(at, hs.clock.now)
    hs.price(price)
    hs.at(hs.clock.now + 1)
    if state(hs) == before:
        return
    for _ in range(2):
        hs.at(hs.clock.now + 1)
    same = 0
    while same < 2:
        before = state(hs)
        hs.at(hs.clock.now + 10)
        same = same + 1 if state(hs) == before else 0


def walk(tmp_path, contracts: int, **venue) -> Harness:  # type: ignore[no-untyped-def]
    hs = Harness(tmp_path, START + 30, stage="FULL", stage_days=10, capped=contracts, ratio=1.0005)
    hs.ex = VenueSim(clock=hs.clock, equity=10_000.0, **venue)
    hs.rt = hs.make_runtime()
    hs.price(float(hs.bar(START)["open"]))
    hs.rt.startup()
    for h in range(START, END, H1):
        b = hs.bar(h)
        step(hs, h + 30, float(b["open"]))
        path = [b["high"], b["low"]] if hs.ex.pos is not None and hs.ex.pos.side < 0 else [b["low"], b["high"]]
        for k, p in enumerate(path + [b["close"]]):
            step(hs, h + 600.0 * (k + 1), float(p))
        if hs.journal.events(kind="CLOSED"):
            break
    hs.journal.close()  # reopened by the reads below
    hs.journal = type(hs.journal)(hs.tmp / "journal.sqlite")
    return hs


def sold(hs: Harness) -> list[tuple[str, int]]:
    """What the trade's exits sold, in order: the leg of a bracket, else the order's id."""
    out = []
    for f in hs.ex.fills[1:]:
        cid = f["client_order_id"]
        out.append((cid.split("-")[3] if cid.startswith("ewb-b-") else cid, f["size"]))
    return out


def moves(hs: Harness) -> list[float]:
    return [e["data"]["stop"] for e in hs.journal.events(kind="STOP_MOVED")]


@pytest.fixture(scope="module", params=[2, 3])
def baseline(request, tmp_path_factory):  # type: ignore[no-untyped-def]
    hs = walk(tmp_path_factory.mktemp(f"base{request.param}"), request.param)
    yield request.param, hs
    hs.journal.close()


def check(hs: Harness, base: Harness, n: int, gap: float) -> None:
    """The walk ended as on the normal venue: the same stops, TP1 for the TP1 portion and the rest at TP2."""
    kinds = Counter(e["kind"] for e in hs.journal.events())
    entered = hs.ex.fills[0]["ts"]
    assert {k: kinds[k] for k in WRONG if kinds[k]} == {} and paused(hs.journal) is None
    assert sold(hs) == [("tp1", 1), ("tp2", n - 1)] == sold(base) and kinds["TP1_FILLED"] == 1
    assert moves(hs) == moves(base) and len(moves(hs)) == 3  # the trail, break-even, its last tick
    assert hs.ex.max_gap(since=entered + 5) <= gap and hs.ex.uncovered() == 0
    assert hs.ex.pos is None and not hs.ex.open_orders()


def test_the_normal_venue_is_walked_clean(baseline):
    n, hs = baseline
    check(hs, hs, n, gap=2.0)
    assert hs.ex.max_gap() <= 2.0 and hs.ex.refusals[EXCEEDS_POSITION] > 0  # the entry too; the overlaps were refused


@pytest.mark.parametrize("quirk,gap", [
    ({"overlap": EXCEEDS_BRACKETED}, 2.0),
    ({"cancel_lag": LAG}, LAG + 1.0),
    ({"order_lag": 2.0}, 2.0),
    ({"order_lag": 2.0, "cancel_lag": LAG}, LAG + 1.0),
], ids=["F1-other-code", "F2-queued-cancel", "F4-late-orders", "F2-F4"])
def test_a_quirk_changes_nothing_in_the_walk(baseline, tmp_path, quirk, gap):
    n, base = baseline
    hs = walk(tmp_path, n, **quirk)
    check(hs, base, n, gap)
    hs.journal.close()


# ---------------------------------------------------------------------------------------------------- the executor alone
class Desk:
    """An executor with an entered trade on a VenueSim."""

    def __init__(self, tmp_path, contracts: int = 3, **venue) -> None:  # type: ignore[no-untyped-def]
        self.clock = Clock()
        self.ex = VenueSim(clock=self.clock, equity=100_000.0, **venue)
        self.ex.set_prices(60_000.0, 60_000.0)
        self.jr = journal(tmp_path)
        self.exe = Executor(self.ex, self.jr, clock=self.clock, sleep=self.clock.sleep)
        self.exe.enter(Enter(entry(), contracts), ctx(self.clock))
        self.clock.now += 10
        self.since = self.clock.now

    def move(self, stop: float) -> None:
        tr = self.exe.trade()
        legs, to = desired_legs(tr, self.ex.pos.contracts, stop, 1.0, 5.0, self.ex.fut_price)
        self.exe.protect(Protect(tuple(legs), stop, to), ctx(self.clock))

    def resting(self) -> list[tuple[str, int, float]]:
        return sorted((o.client_order_id.split("-")[3], o.size - o.filled, o.stop_price) for o in self.ex.orders.values()
                      if o.kind == "BRACKET" and o.status == "OPEN")

    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.jr.events()]

    def gap(self) -> float:
        return self.ex.max_gap(since=self.since)


@pytest.fixture
def desk(tmp_path):  # type: ignore[no-untyped-def]
    made: list[Desk] = []

    def make(contracts: int = 3, **venue) -> Desk:  # type: ignore[no-untyped-def]
        made.append(Desk(tmp_path, contracts, **venue))
        return made[-1]

    yield make
    for d in made:
        d.jr.close()


@pytest.mark.parametrize("code", [EXCEEDS_POSITION, EXCEEDS_BRACKETED, EXCEEDS_BRACKETED.removeprefix("PREVIEW_")])
def test_the_stop_moves_on_either_overlap_code(desk, code):
    """F1: Coinbase's code for a close beside a resting bracket (measured 2026-11-06) may be its code for a bracket too."""
    d = desk(overlap=code)
    d.move(59_500.0)
    assert d.resting() == [("tp1", 1, 59_500.0), ("tp2", 2, 59_500.0)] and d.gap() <= 2.0
    assert "STOP_MOVED" in d.kinds() and "BRACKET_FAILED" not in d.kinds()


def test_a_stop_move_waits_for_the_queued_cancel(desk):
    """F2: the new leg goes out once the cancelled one left the book, not beside it (both it and the restore refused)."""
    d = desk(cancel_lag=LAG)
    d.move(59_500.0)
    assert d.resting() == [("tp1", 1, 59_500.0), ("tp2", 2, 59_500.0)]
    assert "BRACKET_FAILED" not in d.kinds() and d.kinds().count("LEG_GAP") == 2 and d.gap() <= 2 * (LAG + 1.0)


def test_a_cancel_that_stays_queued_costs_one_leg_not_both(desk):
    """F2: still queued at the deadline, nothing is sent and the other leg is not cancelled; the next pass, the cancel
    done, puts both at the new stop."""
    d = desk(cancel_lag=CLEAR_TIMEOUT_S + 4.0)
    sent, t0 = d.ex.calls.count("place_bracket"), d.clock.now
    d.move(59_500.0)
    assert d.clock.now - t0 <= CLEAR_TIMEOUT_S + 4.0  # the wait and a few requests
    assert d.resting() == [("tp2", 2, 59_000.0)] and d.exe.trade().stop_spot == 59_000.0
    assert d.ex.calls.count("place_bracket") == sent + 2  # each leg tried once, nothing sent beside the queued cancel
    d.ex.cancel_lag = 0.0
    d.clock.now += 10
    d.move(59_500.0)
    assert d.resting() == [("tp1", 1, 59_500.0), ("tp2", 2, 59_500.0)]


def test_an_unreadable_book_after_the_cancel_does_not_hold_the_new_leg_back(desk):
    d = desk()
    real = d.ex.cancel

    def cancel(ids):  # type: ignore[no-untyped-def]
        real(ids)
        d.ex.fail_next("open_orders", Unavailable("503"))

    d.ex.cancel = cancel
    d.move(59_500.0)
    assert d.resting() == [("tp1", 1, 59_500.0), ("tp2", 2, 59_500.0)] and d.gap() <= 2.0


@pytest.mark.parametrize("filled", [1, 2])
def test_a_leg_that_fills_while_its_cancel_is_queued_is_not_placed_again(desk, filled):
    """The wait of F2 is time in which the old leg may still fill: only what it has left is replaced."""
    d = desk(5, cancel_lag=LAG)  # a 2-contract TP1 leg and a 3-contract TP2 leg
    real = d.ex.cancel

    def cancel(ids):  # type: ignore[no-untyped-def]
        real(ids)
        d.ex.cancel = real
        d.ex.bracket_fill_cap = filled
        d.ex.set_prices(61_000.0, 61_000.0)  # the TP1 limit
        d.ex.set_prices(60_900.0, 60_900.0)
        d.ex.bracket_fill_cap = None

    d.ex.cancel = cancel
    d.move(59_500.0)
    assert d.ex.pos.contracts == 5 - filled and d.ex.uncovered() == 0
    assert sum(n for _, n, _ in d.resting()) == 5 - filled
    assert [f["size"] for f in d.ex.fills[1:]] == [filled]  # nothing sold again
    assert "BRACKET_FAILED" not in d.kinds()
    seen, events = observe(d.exe.trade(), d.ex.position(), d.ex.open_orders(), d.clock())  # read as what it was
    assert [k for k, _ in events] == [{1: "PARTIAL_FILL", 2: "TP1_FILLED"}[filled]] and seen.tp1_filled == (filled == 2)


def stale_tp1(d: Desk, tp2_size: int | None) -> None:
    """After TP1_SYNC the trade is the 2-contract rest, but the old TP1 leg still rests (placed back over the position, or
    never cancelled) and the TP2 leg is missing or short."""
    ex, tr = d.ex, d.exe.trade()
    ex.cancel([str(leg.order_id) for leg in tr.legs])
    d.clock.now += 30
    ex.close_position("sold-tp1", 1)
    size = 2 - (tp2_size or 0)
    ex.place_bracket(f"ewb-b-{T0}-tp1-8", -1, size, 61_000.0, 59_000.0)
    tr.legs, tr.tp1_filled, tr.gen = [], True, 9
    if tp2_size:
        res = ex.place_bracket(f"ewb-b-{T0}-tp2-9", -1, tp2_size, 62_000.0, 59_000.0)
        tr.legs = [Leg("tp2", tp2_size, 62_000.0, 59_000.0, f"ewb-b-{T0}-tp2-9", res.order_id)]
    d.exe.save(tr)
    ex.set_prices(60_300.0, 60_300.0)  # above break-even, below the TP1 limit
    d.clock.now += 10
    d.since = d.clock.now


@pytest.mark.parametrize("tp2_size", [None, 1])
@pytest.mark.parametrize("lag", [0.0, LAG])
def test_a_stale_bracket_never_blocks_a_wanted_leg(desk, lag, tp2_size):
    """F3: the wanted TP2 leg is refused because of the stale TP1 leg, which was cancelled only once every wanted leg
    rests: neither ever happened."""
    d = desk(cancel_lag=lag)
    stale_tp1(d, tp2_size)
    d.move(59_500.0)
    tr = d.exe.trade()
    assert d.resting() == [("tp2", 2, 60_005.0)]  # break-even
    assert [leg.name for leg in tr.legs] == ["tp2"] and "BRACKET_FAILED" not in d.kinds() and d.gap() <= lag + 1.0


def test_a_stale_bracket_is_put_back_when_the_wanted_leg_still_fails(desk):
    """F3 never trades a working stop for none: the wanted leg refused for another reason after the cancel, the stale
    bracket's terms are placed again."""
    d = desk()
    stale_tp1(d, None)
    real, tries = d.ex.place_bracket, []

    def place(cid, side, size, limit, stop):  # type: ignore[no-untyped-def]
        tries.append(size)
        if len(tries) == 2:
            return PlaceResult(cid, None, False, "INVALID_LIMIT_PRICE")
        return real(cid, side, size, limit, stop)

    d.ex.place_bracket = place
    d.move(59_500.0)
    assert d.resting() == [("tp2", 2, 59_000.0)] and len(tries) == 3  # its terms, listed as the wanted leg
    assert "BRACKET_FAILED" in d.kinds() and "LEG_RESTORED" in d.kinds()


def test_a_stale_bracket_stays_when_its_cancel_would_not_make_the_room(desk):
    """The TP2 leg still covers all 3 contracts and a leftover bracket rests beside it: cancelling the leftover would not
    let the TP1 leg in, so nothing is cancelled for it; the TP2 leg shrinks and the next pass places the TP1 leg."""
    d = desk(overlap=None)
    tr = d.exe.trade()
    d.ex.cancel([str(leg.order_id) for leg in tr.legs])
    d.ex.place_bracket(f"ewb-b-{T0}-tp2-8", -1, 3, 62_000.0, 59_000.0)
    d.ex.place_bracket("ewb-b-7-tp2-1", -1, 1, 62_500.0, 58_000.0)
    d.ex.overlap = EXCEEDS_POSITION
    tr.legs, tr.gen = [], 9
    d.exe.save(tr)
    for _ in range(3):
        d.clock.now += 10
        d.move(59_000.0)
    assert d.resting() == [("tp1", 1, 59_000.0), ("tp2", 2, 59_000.0)]


def synced(d: Desk) -> bool:
    d.ex.set_prices(60_800.0, 60_800.0)
    return d.exe.reduce(1, "TP1_SYNC", ctx(d.clock))


@pytest.mark.parametrize("contracts", [2, 3])
@pytest.mark.parametrize("lag", [0.0, LAG])
def test_a_sized_reduce_fits_beside_the_remaining_leg(desk, lag, contracts):
    """F2 in TP1_SYNC: the TP1 leg is cancelled for the reduce, which goes out once that leg left the book."""
    d = desk(contracts, cancel_lag=lag)
    assert synced(d) is True
    assert d.ex.pos.contracts == contracts - 1 and d.resting() == [("tp2", contracts - 1, 59_000.0)]
    assert d.gap() <= lag + 1.0 and "REDUCE_FAILED" not in d.kinds() and d.exe.trade().tp1_filled


def test_a_tp1_cancel_that_stays_queued_sends_no_reduce(desk):
    d = desk(cancel_lag=60.0)
    t0 = d.clock.now
    assert synced(d) is False
    assert d.ex.pos.contracts == 3 and d.ex.calls.count("close_position") == 1  # only the refused one
    assert d.clock.now - t0 <= 2 * CLEAR_TIMEOUT_S + 5.0 and ("tp2", 2, 59_000.0) in d.resting()
    d.clock.now += 60
    d.ex.cancel_lag = 0.0
    d.move(59_000.0)
    assert d.resting() == [("tp1", 1, 59_000.0), ("tp2", 2, 59_000.0)]


@pytest.mark.parametrize("filled", [1, 2])
def test_a_tp1_leg_that_fills_while_its_cancel_is_queued_is_not_sold_twice(desk, filled):
    d = desk(5, cancel_lag=LAG)
    real = d.ex.cancel

    def cancel(ids):  # type: ignore[no-untyped-def]
        real(ids)
        d.ex.cancel = real
        d.ex.bracket_fill_cap = filled
        d.ex.set_prices(61_000.0, 61_000.0)
        d.ex.bracket_fill_cap = None
        d.ex.set_prices(60_900.0, 60_900.0)

    d.ex.cancel = cancel
    d.ex.set_prices(60_800.0, 60_800.0)
    d.exe.reduce(2, "TP1_SYNC", ctx(d.clock))
    assert d.ex.pos.contracts == 3 and d.resting() == [("tp2", 3, 59_000.0)] and d.ex.uncovered() == 0
    seen, _ = observe(d.exe.trade(), d.ex.position(), d.ex.open_orders(), d.clock())
    assert seen.tp1_filled and seen.pending_reduce is None and "REDUCE_FAILED" not in d.kinds()


# ---------------------------------------------------------------------------------------------------- F4, poll by poll
@pytest.fixture
def held(tmp_path):  # type: ignore[no-untyped-def]
    hs = Harness(tmp_path, START + 30, stage="FULL", stage_days=10, capped=2)
    hs.ex = VenueSim(clock=hs.clock, equity=10_000.0, order_lag=2.0)
    hs.rt = hs.make_runtime()
    h = START
    hs.price(float(hs.bar(h)["open"]))
    hs.rt.startup()
    while hs.ex.pos is None:
        hs.price(float(hs.bar(h)["open"]))
        hs.at(h + 30)
        h += H1
    hs.at(hs.clock.now + 10)
    yield hs
    hs.journal.close()


def fill_tp1(hs: Harness) -> None:
    tr = hs.rt.executor.trade()
    hs.price(tr.tp1_price + tr.direction * 5)


def test_a_tp1_fill_the_orders_do_not_show_yet_changes_nothing_until_confirmed(held):
    """F4: one poll inside the lag. The trade, its legs and the runner's stop stay as they are; the next poll reads the
    fill as the live TP1."""
    before = held.rt.executor.trade()
    placed = held.ex.calls.count("place_bracket")
    held.clock.now += 9.5
    fill_tp1(held)
    held.rt.poll(held.clock())
    tr = held.rt.executor.trade()
    assert (tr.contracts, tr.tp1_n, tr.tp1_filled, tr.legs) == (2, 1, False, before.legs)
    assert held.ex.uncovered() == 0 and held.ex.calls.count("place_bracket") == placed
    assert len(held.journal.events(kind="REDUCTION_UNCONFIRMED")) == 1
    held.at(held.clock.now + 11)
    tr = held.rt.executor.trade()
    assert tr.tp1_filled and held.ex.pos.contracts == 1 and held.ex.uncovered() == 0
    assert not held.journal.events(kind="UNEXPLAINED_REDUCTION") and held.journal.get("trade_scratch").get("reduction") is None
    assert [o.client_order_id.split("-")[3] for o in held.ex.open_orders()] == ["tp2"]


def test_a_reduction_nothing_explains_is_folded_at_the_second_poll(held):
    """Contracts sold by hand: ten seconds later the reads still agree, and it is what it was before."""
    held.ex.conflict = False
    held.ex.close_position("manual-x", 1)
    now = held.clock.now
    held.rt.poll(now)
    held.rt.poll(now + 5)  # too early to confirm
    assert not held.journal.events(kind="UNEXPLAINED_REDUCTION") and held.rt.executor.trade().contracts == 2
    held.rt.poll(now + 10)
    assert held.journal.events(kind="UNEXPLAINED_REDUCTION") and held.rt.executor.trade().contracts == 1
    assert len(held.journal.events(kind="REDUCTION_UNCONFIRMED")) == 1 and held.ex.uncovered() == 0


def test_the_unconfirmed_reduction_survives_a_restart(held):
    held.ex.conflict = False
    held.ex.close_position("manual-x", 1)
    now = held.clock.now
    held.rt.poll(now)
    held.rt = held.make_runtime()
    held.rt.poll(now + 10)
    assert held.journal.events(kind="UNEXPLAINED_REDUCTION")


def test_a_reduction_the_legs_no_longer_cover_is_never_waited_for(held):
    """The wait is safe only because the old legs cover what is left: a leg missing too, the pass protects at once."""
    ex, tr = held.ex, held.rt.executor.trade()
    ex.cancel([leg.order_id for leg in tr.legs])
    ex.close_position("manual-x", 1)
    held.rt.poll(held.clock.now)
    assert not held.journal.events(kind="REDUCTION_UNCONFIRMED") and ex.uncovered() == 0


def test_an_exit_is_not_held_back_by_an_unconfirmed_reduction(held):
    held.ex.conflict = False
    held.ex.close_position("manual-x", 1)
    held.rt.poll(held.clock.now)
    held.rt.target = target(held.rt.target.bar_ts)  # the engine is flat
    held.rt.poll(held.clock.now)
    assert held.ex.pos is None and held.rt.executor.trade().exit_reason == "ENGINE_FLAT"


def test_plan_holds_legs_and_reduces_but_not_the_close(desk):
    d = desk()
    tr, orders = d.exe.trade(), d.ex.open_orders()
    pos = dataclasses.replace(d.ex.pos, contracts=2)
    c = ctx(d.clock)
    held = dataclasses.replace(c, reduction_unconfirmed=True)
    moved = target(T0 + H1, position(stop=59_500.0, tp1_done=True))
    assert any(isinstance(a, (Protect, Reduce)) for a in plan(moved, tr, pos, orders, c))
    assert plan(moved, tr, pos, orders, held) == []
    assert [type(a).__name__ for a in plan(target(T0 + H1), tr, pos, orders, held)] == ["Close"]
    assert live_executor.REDUCTION_CONFIRM_S == 10.0
