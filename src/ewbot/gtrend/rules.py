"""Strategy G's rules as pure functions (Plan 9 spec 2): UTC 4h bars from 1h bars, channels, ATR, the decision.

A channel holds the bars BEFORE a bar, never the bar itself. ATR is A's Wilder ATR on 4h bars and includes the bar it is read
on, which is known at that bar's close. The decision is strategy E's, unchanged."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ewbot.data.candles import aggregate_4h
from ewbot.gtrend.config import ATR_BARS, BAR, exit_bars
from ewbot.indicators import atr_series
from ewbot.types import H1


@dataclass(frozen=True, slots=True)
class Levels:
    """What is known at the close of one 4h bar. Channels are NaN until enough earlier bars exist."""

    close: float
    upper: float  # highest high of the N bars before this one
    lower: float  # lowest low of the N bars before this one
    exit_upper: float  # the same over N/2 bars
    exit_lower: float
    atr: float


def bars_4h(df1h: pd.DataFrame) -> pd.DataFrame:
    """A's aggregate_4h: UTC buckets starting at 00/04/08/12/16/20 with ts = the bucket's start. Only buckets with all 4
    hours: run fill_gaps first, so only the two ends of the data can be incomplete."""
    return aggregate_4h(df1h)


def channel_high(high: np.ndarray, bars: int) -> np.ndarray:
    """Highest high of the ``bars`` bars before each bar; NaN until that many earlier bars exist."""
    return pd.Series(high, dtype="float64").rolling(bars).max().shift(1).to_numpy(dtype=np.float64)


def channel_low(low: np.ndarray, bars: int) -> np.ndarray:
    """Lowest low of the ``bars`` bars before each bar; NaN until that many earlier bars exist."""
    return pd.Series(low, dtype="float64").rolling(bars).min().shift(1).to_numpy(dtype=np.float64)


def atr_4h(d4: pd.DataFrame) -> np.ndarray:
    """A's Wilder ATR over ATR_BARS 4h bars; NaN until ATR_BARS bars have been seen."""
    return atr_series(
        d4["high"].to_numpy(dtype=np.float64),
        d4["low"].to_numpy(dtype=np.float64),
        d4["close"].to_numpy(dtype=np.float64),
        ATR_BARS,
    )


def levels(df1h: pd.DataFrame, n: int) -> dict[int, Levels]:
    """{ts of the 4h bar's last 1h bar: that bar's levels}, for complete 4h bars only. ``df1h`` is gap-filled."""
    d = bars_4h(df1h)
    high = d["high"].to_numpy(dtype=np.float64)
    low = d["low"].to_numpy(dtype=np.float64)
    x = exit_bars(n)
    rows = zip(
        d["ts"].to_numpy(dtype=np.int64),
        d["close"].to_numpy(dtype=np.float64),
        channel_high(high, n),
        channel_low(low, n),
        channel_high(high, x),
        channel_low(low, x),
        atr_4h(d),
    )
    return {
        int(ts) + BAR - H1: Levels(float(c), float(up), float(dn), float(xup), float(xdn), float(atr))
        for ts, c, up, dn, xup, xdn, atr in rows
    }


def decide(direction: int, lv: Levels) -> tuple[bool, int]:
    """(exit the held position?, side to enter or 0) at one 4h close. ``direction`` is 0 when flat. All comparisons are
    strict and a NaN channel compares False, so there is no signal before the channel exists. The N-bar channel lies outside
    the N/2-bar channel, so a close through the opposite N-bar channel is always an exit too: that is the flip."""
    if direction == 0:
        if lv.close > lv.upper:
            return False, 1
        if lv.close < lv.lower:
            return False, -1
        return False, 0
    if direction == 1:
        if lv.close < lv.exit_lower:
            return True, -1 if lv.close < lv.lower else 0
        return False, 0
    if lv.close > lv.exit_upper:
        return True, 1 if lv.close > lv.upper else 0
    return False, 0
