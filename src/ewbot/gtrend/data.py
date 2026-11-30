"""Strategy G's bars before 2024 and the validity of holdout-g.lock (Plan 9 spec 4, 5.3).

Bars: A's BTC 1h cache, read-only, [2017-01-01, 2024-01-01) only. Every read carries a parquet filter, so a bar at or after
2024-01-01 never reaches memory, and no argument lifts it: bars from 2024 on are read only by holdout.py, from strategy G's
own file, after a valid lock.

The number of missing hours is measured at run time from the ts column alone: EXPECTED_HOURS minus the distinct ts in the
window. It is checked before any price is read, because a failed gate ends strategy G for good and a damaged cache must not
reach it.

The lock: lock_valid is True only for a JSON object of kind LOCK_KIND whose sha256 is the digest of its LOCK_BOUND fields. A
file that merely has the name or the shape opens nothing."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from ewbot.gtrend.config import END_TS, MAX_MISSING_HOURS, START_TS
from ewbot.types import H1

PRODUCT = "BTC-USD"
EXPECTED_HOURS = (END_TS - START_TS) // H1  # 61,344: 2,556 days
LAST_TS = END_TS - H1  # 2023-12-31 23:00 UTC
_WINDOW = [("ts", ">=", START_TS), ("ts", "<", END_TS)]
_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

LOCK_KIND = "ewbot-gtrend-holdout"
LOCK_VERSION = 1
LOCK_BOUND = ("kind", "version", "product", "n", "config", "criteria", "code", "a_modules", "pre2024", "count_sha256",
              "walkforward_sha256", "holdout_start", "replay_anchor", "last_bar_ts", "split_ts", "window_end_ts")


class DataWindowError(ValueError):
    """The bars reach 2024, do not cover the window, or miss too many hours."""


class LockError(ValueError):
    """holdout-g.lock is missing or is not a valid strategy-G lock."""


@dataclass(frozen=True, slots=True)
class Coverage:
    first_ts: int | None
    last_ts: int | None
    rows: int  # distinct hours in the window
    missing_hours: int


def cache_file(cache_dir: Path) -> Path:
    return Path(cache_dir) / f"{PRODUCT}_1h.parquet"


def read_ts(path: Path) -> np.ndarray:
    """The ts column of the window. No price is read."""
    return pd.read_parquet(path, engine="pyarrow", columns=["ts"], filters=_WINDOW)["ts"].to_numpy(dtype=np.int64)


def coverage(ts: np.ndarray) -> Coverage:
    uniq = np.unique(ts[(ts >= START_TS) & (ts < END_TS)])
    first, last = (int(uniq[0]), int(uniq[-1])) if uniq.size else (None, None)
    return Coverage(first, last, int(uniq.size), EXPECTED_HOURS - int(uniq.size))


def check_coverage(ts: np.ndarray) -> None:
    cov = coverage(ts)
    if cov.first_ts != START_TS or cov.last_ts != LAST_TS:
        raise DataWindowError(
            f"the cache must run from 2017-01-01 00:00 to 2023-12-31 23:00 UTC, got ts {cov.first_ts} .. {cov.last_ts}: "
            "the stage needs the whole window"
        )
    if cov.missing_hours > MAX_MISSING_HOURS:
        raise DataWindowError(
            f"the cache misses {cov.missing_hours} of {EXPECTED_HOURS} hours, the limit is {MAX_MISSING_HOURS}: "
            "too many flat filled bars for a stage that cannot be repeated"
        )


def refuse_2024(df1h: pd.DataFrame) -> None:
    if len(df1h) and int(df1h["ts"].max()) >= END_TS:
        raise DataWindowError("the bars reach 2024-01-01: strategy G reads nothing from 2024 on before its lock")


def load_btc_1h(cache_dir: Path) -> pd.DataFrame:
    """The window's bars, sorted. Refuses a cache that fails check_coverage before reading a price."""
    path = cache_file(cache_dir)
    check_coverage(read_ts(path))
    df = pd.read_parquet(path, engine="pyarrow", columns=_COLUMNS, filters=_WINDOW)
    df = df.astype({"ts": "int64", **{c: "float64" for c in _COLUMNS[1:]}})
    df = df.sort_values("ts", kind="stable").reset_index(drop=True)
    refuse_2024(df)
    return df


def bars_sha256(df1h: pd.DataFrame) -> str:
    """sha256 of the bars in ts order: their ts (int64) and open/high/low/close/volume (float64). Stages 2 and 3 run only on
    the bars stage 1 ran on."""
    w = df1h.sort_values("ts", kind="stable")
    h = hashlib.sha256()
    h.update(w["ts"].to_numpy(dtype=np.int64).tobytes())
    for col in _COLUMNS[1:]:
        h.update(w[col].to_numpy(dtype=np.float64).tobytes())
    return h.hexdigest()


def lock_digest(lock: Mapping[str, Any]) -> str:
    """sha256 of the sorted compact JSON of the lock's LOCK_BOUND fields."""
    blob = json.dumps({k: lock.get(k) for k in LOCK_BOUND}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def lock_valid(lock_path: Path) -> bool:
    p = Path(lock_path)
    if not p.is_file():
        return False
    try:
        lock = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(lock, dict) and lock.get("kind") == LOCK_KIND and lock.get("sha256") == lock_digest(lock)


def read_lock(lock_path: Path) -> dict[str, Any]:
    if not lock_valid(lock_path):
        raise LockError(f"{lock_path} is missing or not a valid strategy-G lock (its sha256 must be the digest of its fields)")
    return json.loads(Path(lock_path).read_text(encoding="utf-8"))
