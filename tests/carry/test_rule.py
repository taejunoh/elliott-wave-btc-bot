"""config/carry-rule.json as shipped: every constant of the spec, T0 unset, in step with the proxy module."""

from __future__ import annotations

import pytest

from ewbot.carry import evaluate as ev
from ewbot.carry import proxy

from .helpers import base_rule


def test_t0_ships_unset_and_the_rule_refuses_to_load():
    rule = base_rule()
    assert rule["t0_utc"] == "UNSET"
    with pytest.raises(ev.RuleUnset):
        ev.rule_t0(rule)
    with pytest.raises(ev.RuleUnset):
        ev.load_rule(ev.RULE_PATH)


@pytest.mark.parametrize("t0", ["", "2027-01-01T06:00:00Z", None, "tomorrow"])
def test_only_a_midnight_timestamp_counts_as_a_t0(t0):
    with pytest.raises(ev.RuleUnset):
        ev.rule_t0({**base_rule(), "t0_utc": t0})


def test_the_constants_are_the_specs():
    r = base_rule()
    assert (r["window_days"], r["blocks"], r["block_hours"], r["shakedown_hours"]) == (180, 6, 720, 48)
    assert r["blocks"] * r["block_hours"] == r["window_days"] * 24
    assert r["c_fut_fee"] + r["c_fut_slippage"] == pytest.approx(0.00114 + 0.0005)
    assert r["c_spot_fee"] + r["c_spot_slippage"] == pytest.approx(0.0090 + 0.0005)
    assert (r["beta"], r["r_f"], r["go_threshold"], r["stop_threshold"]) == (1.0, 0.0437, 0.085, 0.0437)
    assert (r["q_btc"], r["contract_size"], r["funding_interval"]) == (0.01, "0.01", "3600s")
    assert (r["product_id"], r["spot_product_id"]) == ("BIP-20DEC30-CDE", "BTC-USD")
    assert r["sensitivity"] == {"spot_maker_fee": 0.005, "beta": 0.5, "amortise_months": 12}


def test_the_proxy_constants_in_the_rule_match_the_code():
    r = base_rule()
    assert (r["proxy_buckets"], r["proxy_bucket_seconds"], r["proxy_min_buckets"], r["proxy_premium_divisor"]) == (
        proxy.BUCKETS, proxy.BUCKET_SECONDS, proxy.MIN_BUCKETS, proxy.PREMIUM_DIVISOR)
    assert (r["proxy_weight_new"], r["proxy_weight_previous"]) == (proxy.WEIGHT_NEW, proxy.WEIGHT_PREVIOUS)
