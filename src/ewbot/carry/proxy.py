"""The frozen funding-rate proxy (docs/carry.md): what the hourly rate would be, rebuilt from 1-minute candles.

Coinbase publishes no rate history, so an hour whose official rate was missed can only be filled from the candles.
Rate = 0.75 x premium + 0.25 x previous rate; premium = the mean of 20 three-minute buckets of
(futures - spot) / spot / 24. Each bucket price is the volume-weighted typical price (H + L + C) / 3 of the 1-minute
candles with volume. An hour with fewer than 10 buckets has no premium. Standard library only."""

from __future__ import annotations

from typing import NamedTuple

HOUR = 3600
BUCKETS = 20
BUCKET_SECONDS = 180
MIN_BUCKETS = 10
PREMIUM_DIVISOR = 24
WEIGHT_NEW = 0.75
WEIGHT_PREVIOUS = 0.25


class Candle(NamedTuple):
    start: int  # unix seconds of the minute's start
    high: float
    low: float
    close: float
    volume: float


def parse_candles(payload: dict) -> list[Candle]:
    """The candles of a public candles response. A malformed entry raises ValueError / KeyError."""
    out = []
    for c in payload["candles"]:
        out.append(Candle(int(c["start"]), float(c["high"]), float(c["low"]), float(c["close"]), float(c["volume"])))
    return out


def hour_candles(candles: list[Candle], hour_end: int) -> list[Candle]:
    """The distinct candles whose minute starts inside the hour ending at `hour_end` (unix seconds), oldest first.
    The API's `end` is inclusive, so the candle starting at hour_end comes back too and is dropped here."""
    seen = {c.start: c for c in candles if hour_end - HOUR <= c.start < hour_end}
    return [seen[s] for s in sorted(seen)]


def bucket_prices(candles: list[Candle], hour_end: int) -> list[float | None]:
    """The 20 bucket prices of the hour: volume-weighted mean of (H + L + C) / 3; None for a bucket with no volume."""
    first = hour_end - HOUR
    sums = [[0.0, 0.0] for _ in range(BUCKETS)]
    for c in hour_candles(candles, hour_end):
        if c.volume <= 0:
            continue
        k = (c.start - first) // BUCKET_SECONDS
        sums[k][0] += (c.high + c.low + c.close) / 3 * c.volume
        sums[k][1] += c.volume
    return [s / v if v > 0 else None for s, v in sums]


def hour_premium(fut: list[Candle], spot: list[Candle], hour_end: int) -> tuple[float | None, int]:
    """(premium, number of buckets used): the mean of the buckets' (fut - spot) / spot / 24, None under 10 buckets."""
    premiums = []
    for f, s in zip(bucket_prices(fut, hour_end), bucket_prices(spot, hour_end)):
        if f is not None and s is not None and s > 0:
            premiums.append((f - s) / s / PREMIUM_DIVISOR)
    if len(premiums) < MIN_BUCKETS:
        return None, len(premiums)
    return sum(premiums) / len(premiums), len(premiums)


def proxy_rate(premium: float | None, previous_rate: float | None) -> float | None:
    """0.75 x premium + 0.25 x the previous hour's rate (the official one if there is one, else the proxy).
    With no previous rate at all (the first hour logged) the premium stands alone."""
    if premium is None:
        return None
    if previous_rate is None:
        return premium
    return WEIGHT_NEW * premium + WEIGHT_PREVIOUS * previous_rate
