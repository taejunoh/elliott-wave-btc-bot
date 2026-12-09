"""Builders shared by the carry tests: a rule with T0 set, golden records, a fake API."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ewbot.carry import evaluate as ev
from ewbot.carry.evaluate import Records, iso, parse_ts

ROOT = Path(ev.__file__).resolve().parents[3]
FIXTURES = Path(__file__).parent / "fixtures"
RULE_SHA = "a" * 64
T0 = parse_ts("2027-01-01T00:00:00Z")


def unset_rule_text() -> str:
    """The shipped rule with its T0 put back to the placeholder: the freeze (run on the branch, as its last commit)
    turns the shipped file into a frozen one, so tests that need an unfrozen rule build it from this."""
    text = (ROOT / "config" / "carry-rule.json").read_text(encoding="utf-8")
    return re.sub(r'"t0_utc": "[^"]*"', '"t0_utc": "UNSET"', text, count=1)


def base_rule() -> dict:
    return json.loads(unset_rule_text())


def rule_with_t0(t0: int = T0) -> dict:
    return {**base_rule(), "t0_utc": iso(t0)}


def sample_line(end: int, rate: str | None = "0.00002", *, margin: str = "0.25", ts: int | None = None, **extra) -> dict:
    return {"v": 1, "kind": "sample", "ts": iso(end + 300 if ts is None else ts), "run_id": "1", "code_sha": "x",
            "rule_sha256": RULE_SHA, "product_id": "BIP-20DEC30-CDE", "funding_rate": rate,
            "funding_time": iso(end), "funding_interval": "3600s", "contract_size": "0.01",
            "margin_overnight_short": margin, **extra}


def hour_line(end: int, *, close: float = 50000.0, high: float | None = None, spot: float | None = 50000.0,
              n: int = 60, premium: float | None = None, ts: int | None = None) -> dict:
    return {"v": 1, "kind": "hour", "ts": iso(end + 300 if ts is None else ts), "run_id": "1", "code_sha": "x",
            "rule_sha256": RULE_SHA, "hour_end": iso(end), "bip_n_minutes": n,
            "bip_close": close if n else None, "bip_high": (close if high is None else high) if n else None,
            "bip_low": close if n else None, "bip_volume": 1.0 if n else None, "spot_close": spot,
            "proxy_premium": premium, "proxy_buckets": 20 if premium is not None else 0}


def golden(rule: dict, *, rate: str = "0.00002", price=lambda h: 50000.0, high=None, spot=lambda h: 50000.0,
           rate_of=None, tail: int = 2) -> Records:
    """One sample and one hour line for every hour T0 .. T_end (+ `tail` more hours so the newest record is
    T_end + 2 h old): the spec's golden case with flat prices."""
    t0, t_end = ev.rule_t0(rule), ev.rule_t_end(rule)
    rec = Records()
    for k in range(0, (t_end - t0) // 3600 + 1 + tail):
        end = t0 + k * 3600
        close = price(k)
        rec.hours.append(hour_line(end, close=close, high=None if high is None else high(k), spot=spot(k)))
        if k >= 1 and end <= t_end:
            rec.samples.append(sample_line(end, rate if rate_of is None else rate_of(k)))
    return rec


def until(rec: Records, now: int) -> Records:
    """The records as they stood at `now`: nothing written later exists yet."""
    return Records(samples=[s for s in rec.samples if parse_ts(s["ts"]) <= now],
                   hours=[h for h in rec.hours if parse_ts(h["ts"]) <= now])


def write_records(data_dir: Path, rec: Records) -> None:
    """The records as samples-YYYY-MM.jsonl files, oldest first."""
    data_dir.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, list[dict]] = {}
    for r in sorted((*rec.samples, *rec.hours), key=lambda r: r["ts"]):
        by_month.setdefault(r["ts"][:7], []).append(r)
    for month, lines in by_month.items():
        (data_dir / f"samples-{month}.jsonl").write_text(
            "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in lines), encoding="utf-8")


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def scaled_candles(payload: dict, factor: float) -> dict:
    """The candles response with every price divided by `factor` (a spot series under a futures one)."""
    out = []
    for c in payload["candles"]:
        out.append({**c, **{k: str(float(c[k]) / factor) for k in ("high", "low", "open", "close")}})
    return {"candles": out}


class FakeApi:
    """`get(url)` for the logger: the saved real product, books and candles; spot candles scaled to a chosen basis."""

    def __init__(self, *, basis: float = 1.0024, product: dict | None = None, fail: tuple[str, ...] = ()):
        self.product = fixture("product-BIP-20DEC30-CDE.json") if product is None else product
        self.basis, self.fail, self.calls, self.kwargs = basis, fail, [], []
        self.fut_candles = fixture("candles-BIP-20DEC30-CDE-1m.json")

    def __call__(self, url: str, **kw) -> dict:
        self.calls.append(url)
        self.kwargs.append(kw)
        if any(token in url for token in self.fail):
            raise_fetch()
        if "/candles" in url:
            return self.fut_candles if "BIP-20DEC30-CDE" in url else scaled_candles(self.fut_candles, self.basis)
        if "/product_book" in url:
            return fixture("book-BIP-20DEC30-CDE.json" if "BIP-20DEC30-CDE" in url else "book-BTC-USD.json")
        return self.product


def raise_fetch():
    from ewbot.carry.logger import FetchError
    raise FetchError("simulated failure")


FIXTURE_NOW = parse_ts("2026-12-09T22:21:30Z")  # when the product fixture was saved
FIXTURE_HOUR = parse_ts("2026-12-09T22:00:00Z")
