from __future__ import annotations

import pytest

from ewbot.carry import proxy
from ewbot.carry.proxy import Candle

E = 1_800_000_000 // 3600 * 3600


def minutes(price: float, *, hour_end: int = E, volume: float = 1.0, skip=()) -> list[Candle]:
    return [Candle(hour_end - 3600 + 60 * i, price, price, price, volume) for i in range(60) if i not in skip]


def test_a_constant_24_bp_basis_is_a_premium_of_one_bp_per_hour():
    fut, spot = minutes(50_120.0), minutes(50_000.0)  # 50,120 / 50,000 = 1.0024
    premium, buckets = proxy.hour_premium(fut, spot, E)
    assert buckets == 20
    assert premium == pytest.approx(0.0001)


def test_the_rate_smooths_the_premium_with_the_previous_rate_by_hand():
    assert proxy.proxy_rate(0.0001, 0.00004) == pytest.approx(0.75 * 0.0001 + 0.25 * 0.00004)
    assert proxy.proxy_rate(0.0001, 0.0) == pytest.approx(0.000075)
    assert proxy.proxy_rate(0.0001, None) == 0.0001  # first hour: the premium alone
    assert proxy.proxy_rate(None, 0.00004) is None


def test_a_bucket_is_the_volume_weighted_typical_price():
    candles = [Candle(E - 3600, 12.0, 6.0, 9.0, 1.0), Candle(E - 3540, 20.0, 10.0, 15.0, 3.0)]  # typical 9 and 15
    first = proxy.bucket_prices(candles, E)[0]
    assert first == pytest.approx((9 * 1 + 15 * 3) / 4)
    assert proxy.bucket_prices(candles, E)[1] is None  # no volume there


def test_candles_without_volume_and_outside_the_hour_do_not_count():
    candles = minutes(100.0, skip=range(0, 3)) + [Candle(E, 1e9, 1e9, 1e9, 5.0), Candle(E - 3660, 1e9, 1e9, 1e9, 5.0),
                                                    Candle(E - 3480, 1e9, 1e9, 1e9, 0.0)]
    assert proxy.bucket_prices(candles, E)[0] is None  # minutes 0-2 are gone; the zero-volume one is ignored
    assert all(p == pytest.approx(100.0) for p in proxy.bucket_prices(candles, E)[1:])


def test_fewer_than_ten_buckets_have_no_premium():
    fut, spot = minutes(50_120.0, skip=range(0, 30)), minutes(50_000.0)  # first 10 buckets gone: 10 left
    assert proxy.hour_premium(fut, spot, E)[1] == 10 and proxy.hour_premium(fut, spot, E)[0] is not None
    fut = minutes(50_120.0, skip=range(0, 33))
    premium, buckets = proxy.hour_premium(fut, spot, E)
    assert (premium, buckets) == (None, 9)
    assert proxy.hour_premium([], spot, E) == (None, 0)


def test_the_real_candles_parse():
    from .helpers import fixture
    candles = proxy.parse_candles(fixture("candles-BIP-20DEC30-CDE-1m.json"))
    assert len(candles) == 61  # the API's inclusive end returns the minute that starts at the hour's end too
    assert len(proxy.hour_candles(candles, 1796853600)) == 60
