from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ewbot.gtrend import data
from ewbot.gtrend.config import END_TS, MAX_MISSING_HOURS, START_TS
from ewbot.gtrend.data import (
    EXPECTED_HOURS,
    LAST_TS,
    LOCK_BOUND,
    LOCK_KIND,
    DataWindowError,
    LockError,
    bars_sha256,
    cache_file,
    check_coverage,
    coverage,
    load_btc_1h,
    lock_digest,
    lock_valid,
    read_lock,
    refuse_2024,
)
from ewbot.types import H1

WINDOW = np.arange(START_TS, END_TS, H1, dtype=np.int64)


def frame(ts: np.ndarray, price: float = 1.0) -> pd.DataFrame:
    prices = {c: price for c in ("open", "high", "low", "close", "volume")}
    return pd.DataFrame({"ts": pd.Series(ts, dtype="int64"), **prices})


def holes(k: int) -> np.ndarray:
    """The window without k hours from its middle."""
    return np.delete(WINDOW, np.arange(1000, 1000 + k))


def write(tmp_path: Path, df: pd.DataFrame) -> Path:
    df.to_parquet(cache_file(tmp_path), index=False)
    return tmp_path


def test_the_cache_file_is_a_s_btc_1h_cache(tmp_path):
    assert cache_file(tmp_path) == tmp_path / "BTC-USD_1h.parquet"


def test_the_window_and_the_limit():
    assert EXPECTED_HOURS == 2_556 * 24 == 61_344 == WINDOW.size
    assert LAST_TS == WINDOW[-1]
    assert MAX_MISSING_HOURS == 300


# ----------------------------------------------------------------------------- coverage, from ts alone


def test_missing_hours_are_measured_from_the_distinct_ts_in_the_window():
    assert coverage(WINDOW).missing_hours == 0
    assert coverage(holes(3)).missing_hours == 3
    assert coverage(np.concatenate([holes(3), WINDOW[:5]])).missing_hours == 3  # duplicates hide no hole
    cov = coverage(holes(3))
    assert (cov.first_ts, cov.last_ts, cov.rows) == (START_TS, LAST_TS, EXPECTED_HOURS - 3)
    assert coverage(np.array([], dtype=np.int64)).missing_hours == EXPECTED_HOURS


def test_the_limit_of_missing_hours_is_inclusive():
    check_coverage(holes(MAX_MISSING_HOURS))
    with pytest.raises(DataWindowError, match="misses 301 of 61344 hours"):
        check_coverage(holes(MAX_MISSING_HOURS + 1))


@pytest.mark.parametrize("ts", [WINDOW[1:], WINDOW[:-1], np.array([], dtype=np.int64)], ids=["first", "last", "empty"])
def test_a_cache_that_does_not_cover_the_window_is_refused(ts):
    with pytest.raises(DataWindowError, match="2017-01-01"):
        check_coverage(ts)


# ----------------------------------------------------------------------------- the 2024 guard


def test_a_frame_with_a_2024_bar_is_refused():
    refuse_2024(frame(WINDOW[-2:]))
    refuse_2024(frame(np.array([], dtype=np.int64)))
    with pytest.raises(DataWindowError, match="2024"):
        refuse_2024(frame(np.array([LAST_TS, END_TS])))


def test_a_parquet_with_2024_bars_and_bars_before_2017_gives_only_the_window(tmp_path):
    outside = np.array([START_TS - 2 * H1, START_TS - H1, END_TS, END_TS + H1, END_TS + 2 * H1])
    write(tmp_path, pd.concat([frame(outside, 1e9), frame(WINDOW)]))
    raw = pd.read_parquet(cache_file(tmp_path), columns=["ts"])["ts"]
    assert raw.max() == END_TS + 2 * H1 and raw.min() == START_TS - 2 * H1  # non-vacuity: they are in the file
    df = load_btc_1h(tmp_path)
    assert df["ts"].tolist() == WINDOW.tolist()
    assert df["close"].max() == 1.0


def test_every_read_is_filtered_by_the_parquet_reader_and_the_check_reads_ts_alone_first(tmp_path, monkeypatch):
    write(tmp_path, frame(WINDOW))
    calls = []
    real = pd.read_parquet

    def spy(path, **kw):
        calls.append(kw)
        return real(path, **kw)

    monkeypatch.setattr(data.pd, "read_parquet", spy)
    load_btc_1h(tmp_path)
    assert [c["columns"] for c in calls] == [["ts"], ["ts", "open", "high", "low", "close", "volume"]]
    for c in calls:
        assert ("ts", "<", END_TS) in c["filters"] and ("ts", ">=", START_TS) in c["filters"]
        assert c["engine"] == "pyarrow"


def test_a_refused_cache_has_no_price_read(tmp_path, monkeypatch):
    write(tmp_path, frame(holes(MAX_MISSING_HOURS + 1)))
    calls = []
    real = pd.read_parquet

    def spy(path, **kw):
        calls.append(kw["columns"])
        return real(path, **kw)

    monkeypatch.setattr(data.pd, "read_parquet", spy)
    with pytest.raises(DataWindowError, match="misses 301"):
        load_btc_1h(tmp_path)
    assert calls == [["ts"]]


def test_no_keyword_of_the_pre_2024_reader_opens_2024(tmp_path):
    write(tmp_path, frame(WINDOW))
    with pytest.raises(TypeError, match="unlock_holdout_g"):
        load_btc_1h(tmp_path, unlock_holdout_g=True)


def test_reading_leaves_the_cache_file_as_it_was(tmp_path):
    write(tmp_path, frame(WINDOW))
    path = cache_file(tmp_path)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    load_btc_1h(tmp_path)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


# ----------------------------------------------------------------------------- the hash of the bars


def test_the_hash_of_the_bars_follows_every_value_and_not_the_row_order():
    df = frame(WINDOW[:5])
    assert bars_sha256(df) == bars_sha256(df.iloc[::-1])
    assert len(bars_sha256(df)) == 64
    for col in ("ts", "open", "high", "low", "close", "volume"):
        changed = df.copy()
        changed.loc[2, col] += 1
        assert bars_sha256(changed) != bars_sha256(df), col
    assert bars_sha256(frame(WINDOW[:4])) != bars_sha256(df)


# ----------------------------------------------------------------------------- holdout-g.lock validity


def a_lock() -> dict:
    lock = {k: f"value of {k}" for k in LOCK_BOUND}
    lock["kind"] = LOCK_KIND
    lock["sha256"] = lock_digest(lock)
    return lock


def test_a_lock_is_valid_only_when_its_sha256_is_the_digest_of_its_bound_fields(tmp_path):
    path = tmp_path / "holdout-g.lock"
    assert not lock_valid(path)  # missing
    lock = a_lock()
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert lock_valid(path) and read_lock(path) == lock
    lock["attempts"] = [{"started": "x"}]  # fields outside LOCK_BOUND are not in the digest
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert lock_valid(path)
    for field in LOCK_BOUND:
        changed = {**a_lock(), field: "changed"}
        path.write_text(json.dumps(changed), encoding="utf-8")
        assert not lock_valid(path), field


@pytest.mark.parametrize("text", ["", "{}", "[]", "not json", json.dumps({"kind": LOCK_KIND}),
                                  json.dumps({"kind": LOCK_KIND, "sha256": "0" * 64})],
                         ids=["empty", "object", "list", "text", "kind-only", "wrong-digest"])
def test_a_file_that_only_has_the_name_or_the_shape_is_no_lock(tmp_path, text):
    path = tmp_path / "holdout-g.lock"
    path.write_text(text, encoding="utf-8")
    assert not lock_valid(path)
    with pytest.raises(LockError, match="not a valid strategy-G lock"):
        read_lock(path)


def test_a_lock_of_another_kind_is_no_lock(tmp_path):
    lock = {**a_lock(), "kind": "ewbot-aeth-holdout"}
    lock["sha256"] = lock_digest(lock)
    path = tmp_path / "holdout-g.lock"
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert not lock_valid(path)
