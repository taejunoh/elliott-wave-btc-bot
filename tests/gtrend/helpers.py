"""Hand-built hourly paths for strategy G's tests. Every expected number in the tests is computed by hand from these.

A "bar" here is one UTC 4h bar = 4 hourly rows. Bar i starts at T0 + i x 4h."""

from __future__ import annotations

import dataclasses

import pandas as pd

from ewbot.config import CostParams
from ewbot.gtrend.config import COSTS

T0 = 1_483_228_800  # 2017-01-01 00:00 UTC, a Sunday; bar 161 is Friday 2017-01-27 20:00-24:00 UTC
H = 3600
B = 14_400
FREE = CostParams(fee_rate=0.0, slippage=0.0, funding_apr_long=0.0)
FUNDING_ONLY = CostParams(fee_rate=0.0, slippage=0.0, funding_apr_long=0.10)
NO_FUNDING = dataclasses.replace(COSTS, funding_apr_long=0.0)  # G's fee 0.114% and slippage 0.05%


def at(i: int, hour: int = 0) -> int:
    """The open time of hour ``hour`` (0-3) of 4h bar i."""
    return T0 + i * B + hour * H


def bar4(i: int, o: float, hi: float, lo: float, c: float, *, low_hour: int = 2, high_hour: int = 1) -> list[dict]:
    """4h bar i's 4 hourly rows: flat at o, the bar's high in high_hour, its low in low_hour, the close in the last hour."""
    rows = []
    for k in range(4):
        close = c if k == 3 else o
        rows.append({
            "ts": at(i, k),
            "open": o,
            "high": max(o, close, hi if k == high_hour else o),
            "low": min(o, close, lo if k == low_hour else o),
            "close": close,
            "volume": 1.0,
        })
    return rows


def quiet(i: int, p: float) -> list[dict]:
    """A bar at p with high p + 5 and low p - 5: a true range of 10 while the previous close is within 5 of p."""
    return bar4(i, p, p + 5.0, p - 5.0, p)


def flat(i: int, p: float) -> list[dict]:
    """A bar that never leaves p."""
    return bar4(i, p, p, p, p)


def with_hour(rows: list[dict], k: int, o: float, hi: float, lo: float, c: float) -> list[dict]:
    out = [dict(r) for r in rows]
    out[k].update(open=o, high=hi, low=lo, close=c)
    return out


def frame(*bars: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([r for b in bars for r in b]).astype({"ts": "int64"})


def base() -> list[list[dict]]:
    """Bars 0-19 at 100: the 20-bar channel is 105 / 95 and the 20-bar ATR is exactly 10."""
    return [quiet(i, 100.0) for i in range(20)]


def long_setup() -> list[list[dict]]:
    """base + bar 20 closing at 109 with a high of 110: long signal (109 > 105), and only because bar 20 is not in its own
    channel. True range 10 (110 - 100), so ATR stays 10. The entry fills at bar 21's open."""
    return [*base(), bar4(20, 100.0, 110.0, 100.0, 109.0)]


def short_setup() -> list[list[dict]]:
    """base + bar 20 closing at 91 with a low of 90: short signal (91 < 95). True range 10, so ATR stays 10."""
    return [*base(), bar4(20, 100.0, 100.0, 90.0, 91.0)]


def flip_path() -> pd.DataFrame:
    """Long from bar 21 at 110 (stop 90), then a close at 91 on bar 25, below both channels (95): flip at bar 26's open, 92.
    Without costs: 1000 contracts long, -180; 915 contracts short, closed at the end at 92. Two entries for N = 20."""
    return frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 25)], bar4(25, 110.0, 115.0, 90.5, 91.0), quiet(26, 92.0))


def random_walk(start_ts: int, end_ts: int, seed: int = 7, price: float = 1_000.0) -> pd.DataFrame:
    """Seeded hourly bars on [start_ts, end_ts): a synthetic path for the tests of stages 2 and 3. No market data."""
    import numpy as np

    rng = np.random.default_rng(seed)
    ts = np.arange(start_ts, end_ts, H, dtype=np.int64)
    close = price * np.exp(np.cumsum(rng.normal(0.00002, 0.008, ts.size)))
    open_ = np.concatenate([[price], close[:-1]])
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0.0, 0.002, ts.size)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0.0, 0.002, ts.size)))
    return pd.DataFrame({"ts": ts, "open": open_, "high": high, "low": low, "close": close, "volume": 1.0})


def count_report(df: pd.DataFrame, entries: tuple[int, int, int, int] = (390, 234, 204, 132)) -> dict:
    """A stage-1 report for ``df`` with the given entries of N = 20, 40, 55, 100 (hand-made counts; the real hashes)."""
    from ewbot.gtrend import count

    return count.build_report({n: count.CandidateCount({2019: e}, 0) for n, e in zip((20, 40, 55, 100), entries)}, df)


def commit_reports(root, *paths) -> None:
    """Force-add and commit ``paths`` (stage reports live under the ignored reports/ folder) in the repository at ``root``:
    stages 2 and 3 accept only a report committed in HEAD, byte for byte."""
    import subprocess

    def run(*args: str) -> None:
        subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)

    rels = [str(p.relative_to(root)) if hasattr(p, "relative_to") and p.is_absolute() else str(p) for p in paths]
    run("add", "-f", "--", *rels)
    run("commit", "-q", "-m", "record", "--", *rels)
