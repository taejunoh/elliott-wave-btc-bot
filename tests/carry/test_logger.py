"""The logger: parsing the real product record, the error paths, dedup, retries, backfill, status and the daily report."""

from __future__ import annotations

import copy
import io
import json
import urllib.error

import pytest

from ewbot.carry import evaluate as ev
from ewbot.carry import logger as lg
from ewbot.carry.evaluate import iso, parse_ts

from .helpers import FIXTURE_HOUR, FIXTURE_NOW, RULE_SHA, FakeApi, fixture, rule_with_t0, unset_rule_text

RULE = rule_with_t0(parse_ts("2026-12-12T00:00:00Z"))


def run(data, api=None, now=FIXTURE_NOW, notify=None, **kw):
    return lg.run(data, now=now, get=api or FakeApi(), rule=RULE, rule_sha256=RULE_SHA, code_sha="abc123", run_id="42",
                  notify=notify, **kw)


def lines(data, prefix="samples"):
    out = []
    for path in sorted(data.glob(f"{prefix}-*.jsonl")):
        out += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return out


def kinds(data, kind, prefix="samples"):
    return [x for x in lines(data, prefix) if x["kind"] == kind]


# ---- 1: the saved real response parses to the exact strings --------------------------------------------------

def test_a_saved_real_product_response_parses_to_the_exact_strings():
    fields = lg.parse_product(fixture("product-BIP-20DEC30-CDE.json"), RULE)
    assert fields == {
        "product_id": "BIP-20DEC30-CDE",
        "funding_rate": "0.000011", "funding_time": "2026-12-09T22:00:00Z", "funding_interval": "3600s",
        "index_price": "50185.092002", "price": "50160", "mid_market_price": "50145", "settlement_price": "47465",
        "open_interest": "214600", "contract_size": "0.01",
        "margin_overnight_long": "0.21025", "margin_overnight_short": "0.256625",
        "margin_intraday_long": "0.100079", "margin_intraday_short": "0.0999811",
        "session_open": True, "session_state": "FCM_TRADING_SESSION_STATE_OPEN", "trading_disabled": False,
    }
    assert all(isinstance(fields[k], str) for k in ("funding_rate", "index_price", "price", "open_interest"))
    lg.check_sample(fields, FIXTURE_NOW)  # and it passes the sanity checks as saved


def test_the_saved_books_parse_to_best_bid_and_ask_strings():
    assert lg.parse_book(fixture("book-BIP-20DEC30-CDE.json")) == ("50130", "50155")
    assert lg.parse_book(fixture("book-BTC-USD.json")) == ("50135.89", "50135.9")
    assert lg.parse_book({"pricebook": {"bids": [], "asks": []}}) == (None, None)
    assert lg.parse_book({}) == (None, None)


def test_a_run_on_the_real_response_writes_a_complete_sample_and_one_hour(tmp_path):
    assert run(tmp_path) == 0
    (sample,) = kinds(tmp_path, "sample")
    assert list(sample)[:5] == ["v", "kind", "ts", "run_id", "code_sha"]
    assert sample["ts"] == iso(FIXTURE_NOW) and sample["run_id"] == "42" and sample["rule_sha256"] == RULE_SHA
    assert (sample["bip_bid"], sample["bip_ask"], sample["spot_bid"], sample["spot_ask"]) == (
        "50130", "50155", "50135.89", "50135.9")
    assert sample["funding_rate"] == "0.000011" and "revised" not in sample
    (hour,) = kinds(tmp_path, "hour")
    assert hour["hour_end"] == iso(FIXTURE_HOUR) and hour["bip_n_minutes"] == 60
    assert hour["bip_close"] == 49990.0 and hour["spot_close"] == pytest.approx(49990.0 / 1.0024)
    assert hour["bip_high"] >= hour["bip_close"] >= hour["bip_low"]  # the minute that starts at 22:00 is not in the hour
    assert hour["proxy_buckets"] == 20 and hour["proxy_premium"] == pytest.approx(0.0001)  # a 24 bp basis
    assert (tmp_path / "status.json").exists() and (tmp_path / "REPORT.md").exists()


# ---- 2: a bad product record is an error line, exit 1, no sample ---------------------------------------------

def broken(**fpd):
    payload = copy.deepcopy(fixture("product-BIP-20DEC30-CDE.json"))
    for key, value in fpd.items():
        if value is KeyError:
            del payload["future_product_details"][key]
        else:
            payload["future_product_details"][key] = value
    return payload


@pytest.mark.parametrize("fpd", [
    {"funding_rate": ""}, {"funding_rate": KeyError}, {"funding_rate": None}, {"funding_rate": "abc"},
    {"funding_rate": "NaN"}, {"funding_rate": "0.01"}, {"funding_rate": "-0.02"},
    {"funding_time": "2026-12-10T00:00:00Z"}, {"funding_time": None}, {"funding_time": "yesterday"},
])
def test_a_missing_or_absurd_record_is_an_error_line_and_exit_1(tmp_path, fpd):
    assert run(tmp_path, FakeApi(product=broken(**fpd))) == 1
    assert kinds(tmp_path, "sample") == [] and kinds(tmp_path, "hour") == []
    (err,) = lines(tmp_path, "errors")
    assert err["kind"] == "error" and err["stage"] == "product" and err["run_id"] == "42" and err["message"]
    assert not (tmp_path / "status.json").exists()


def test_a_product_response_without_future_details_is_an_error(tmp_path):
    assert run(tmp_path, FakeApi(product={"product_id": "BIP-20DEC30-CDE", "price": "1"})) == 1
    assert len(lines(tmp_path, "errors")) == 1


# ---- 3: one hour, three sightings; a changed rate is flagged -------------------------------------------------

def test_three_samples_of_one_funding_time_are_one_sample_and_one_hour(tmp_path):
    for minute in (0, 12, 42):
        assert run(tmp_path, now=FIXTURE_NOW + 60 * minute // 2) == 0
    assert len(kinds(tmp_path, "sample")) == 1 and len(kinds(tmp_path, "hour")) == 1


def test_a_changed_rate_for_a_seen_funding_time_is_logged_once_as_revised(tmp_path):
    assert run(tmp_path) == 0
    api = FakeApi(product=broken(funding_rate="0.000013"))
    assert run(tmp_path, api, now=FIXTURE_NOW + 600) == 0
    assert run(tmp_path, api, now=FIXTURE_NOW + 1200) == 0  # the same revised rate again: nothing new
    first, second = kinds(tmp_path, "sample")
    assert first["funding_rate"] == "0.000011" and "revised" not in first
    assert second["funding_rate"] == "0.000013" and second["revised"] is True
    assert len(kinds(tmp_path, "hour")) == 1
    rows, _, _ = ev.build_rows(RULE, ev.read_records(tmp_path), FIXTURE_HOUR, FIXTURE_HOUR)
    assert rows[-1].official == pytest.approx(0.000013)


def test_an_equal_rate_written_differently_is_not_a_revision(tmp_path):
    assert run(tmp_path) == 0
    assert run(tmp_path, FakeApi(product=broken(funding_rate="0.0000110")), now=FIXTURE_NOW + 600) == 0
    assert len(kinds(tmp_path, "sample")) == 1


def test_the_next_funding_time_is_a_new_sample_and_a_new_hour(tmp_path):
    assert run(tmp_path) == 0
    nxt = broken(funding_time="2026-12-09T23:00:00Z", funding_rate="0.000012")
    assert run(tmp_path, FakeApi(product=nxt), now=FIXTURE_HOUR + 3600 + 700) == 0
    assert [s["funding_time"] for s in kinds(tmp_path, "sample")] == ["2026-12-09T22:00:00Z", "2026-12-09T23:00:00Z"]
    # the saved series holds one minute of the 23:00 hour (the one that starts at 22:00 is the 22:00 hour's end)
    assert [(h["hour_end"], h["bip_n_minutes"]) for h in kinds(tmp_path, "hour")] == [
        ("2026-12-09T22:00:00Z", 60), ("2026-12-09T23:00:00Z", 1)]


# ---- 10: retries ---------------------------------------------------------------------------------------------

class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_500(url):
    return urllib.error.HTTPError(url, 500, "server error", {}, io.BytesIO(b"{}"))


def test_two_500s_then_200_give_one_record(tmp_path):
    attempts, waits = [], []

    def opener(request, timeout):
        attempts.append(timeout)
        if len(attempts) <= 2:
            raise http_500(request.full_url)
        return Resp(json.dumps(fixture("product-BIP-20DEC30-CDE.json")).encode())

    api = FakeApi()
    def get(url, **kw):
        if "/products/BIP-20DEC30-CDE?" in url + "?" and "/candles" not in url and "/product_book" not in url:
            return lg.get_json(url, opener=opener, sleep=waits.append, **kw)
        return api(url, **kw)

    assert lg.run(tmp_path, now=FIXTURE_NOW, get=get, rule=RULE, rule_sha256=RULE_SHA, code_sha="c", run_id="1") == 0
    assert attempts == [15, 15, 15] and waits == [2, 5]  # 15 s timeout, waits 2 then 5
    assert len(kinds(tmp_path, "sample")) == 1 and lines(tmp_path, "errors") == []


def test_four_failures_give_an_error_line_and_exit_1(tmp_path):
    waits, tries = [], []

    def opener(request, timeout):
        tries.append(1)
        raise http_500(request.full_url)

    def get(url):
        return lg.get_json(url, opener=opener, sleep=waits.append)

    assert lg.run(tmp_path, now=FIXTURE_NOW, get=get, rule=RULE, rule_sha256=RULE_SHA, code_sha="c", run_id="1") == 1
    assert len(tries) == 4 and waits == [2, 5, 15]
    assert kinds(tmp_path, "sample") == []
    (err,) = lines(tmp_path, "errors")
    assert "4 attempts failed" in err["message"] and "500" in err["message"]


@pytest.mark.parametrize("failure", [TimeoutError("timed out"), urllib.error.URLError("dns"), ValueError("bad json")])
def test_timeouts_connection_errors_and_bad_json_are_retried_too(failure):
    calls = []

    def opener(request, timeout):
        calls.append(1)
        if len(calls) < 4:
            raise failure
        return Resp(b'{"ok": 1}')

    assert lg.get_json("https://x", opener=opener, sleep=lambda s: None) == {"ok": 1}


# ---- soft failures and backfill ------------------------------------------------------------------------------

def test_book_calls_get_one_attempt_with_a_5_second_timeout(tmp_path):
    api = FakeApi()
    assert run(tmp_path, api) == 0
    books = [kw for url, kw in zip(api.calls, api.kwargs) if "/product_book" in url]
    assert len(books) == 2 and all(kw == {"timeout": 5, "attempts": 1} for kw in books)
    others = [kw for url, kw in zip(api.calls, api.kwargs) if "/product_book" not in url]
    assert all(kw == {} for kw in others)  # the product and the candles keep the 4 attempts


def test_a_slow_book_costs_one_5_second_attempt_and_never_the_sample(tmp_path):
    tries, waits = [], []

    def opener(request, timeout):
        tries.append(timeout)
        raise TimeoutError("timed out")

    api = FakeApi()

    def get(url, **kw):
        if "/product_book" in url:
            return lg.get_json(url, opener=opener, sleep=waits.append, **kw)
        return api(url)

    assert lg.run(tmp_path, now=FIXTURE_NOW, get=get, rule=RULE, rule_sha256=RULE_SHA, code_sha="c", run_id="1") == 0
    assert tries == [5, 5] and waits == []  # one attempt per book, no waits
    (sample,) = kinds(tmp_path, "sample")
    assert sample["bip_bid"] is None and sample["funding_rate"] == "0.000011"


def test_a_book_failure_is_soft_and_leaves_null_fields(tmp_path):
    assert run(tmp_path, FakeApi(fail=("product_book",))) == 0
    (sample,) = kinds(tmp_path, "sample")
    assert (sample["bip_bid"], sample["bip_ask"], sample["spot_bid"], sample["spot_ask"]) == (None, None, None, None)
    assert sample["funding_rate"] == "0.000011"


def test_a_candle_failure_is_soft_and_the_next_run_backfills_the_hour(tmp_path):
    assert run(tmp_path, FakeApi(fail=("/candles",))) == 0
    assert len(kinds(tmp_path, "sample")) == 1 and kinds(tmp_path, "hour") == []
    assert run(tmp_path, now=FIXTURE_NOW + 1800) == 0
    assert len(kinds(tmp_path, "sample")) == 1  # the rate was not logged twice
    assert [h["hour_end"] for h in kinds(tmp_path, "hour")] == ["2026-12-09T22:00:00Z"]


def test_a_failed_spot_series_does_not_write_a_half_hour(tmp_path):
    assert run(tmp_path, FakeApi(fail=("BTC-USD/candles",))) == 0
    assert kinds(tmp_path, "hour") == []


def test_missing_hours_are_backfilled_from_the_first_hour_logged_up_to_14_days(tmp_path):
    rec = ev.Records(samples=[{"funding_time": "2026-11-01T00:00:00Z"}], hours=[{"hour_end": "2026-11-01T05:00:00Z"}])
    now = parse_ts("2026-12-09T22:21:30Z")
    missing = lg.missing_hours(rec, now)
    assert missing[0] == (now - 120) // 3600 * 3600 - 14 * 86400 and missing[-1] == FIXTURE_HOUR
    assert len(missing) == 14 * 24 + 1
    rec = ev.Records(samples=[{"funding_time": "2026-12-09T20:00:00Z"}], hours=[{"hour_end": "2026-12-09T21:00:00Z"}])
    assert [iso(e) for e in lg.missing_hours(rec, now)] == ["2026-12-09T20:00:00Z", "2026-12-09T22:00:00Z"]
    assert lg.missing_hours(ev.Records(), now) == []


def test_an_hour_is_complete_two_minutes_after_it_ends(tmp_path):
    rec = ev.Records(samples=[{"funding_time": "2026-12-09T21:00:00Z"}])
    assert [iso(e) for e in lg.missing_hours(rec, FIXTURE_HOUR + 119)] == ["2026-12-09T21:00:00Z"]
    assert [iso(e) for e in lg.missing_hours(rec, FIXTURE_HOUR + 120)] == ["2026-12-09T21:00:00Z", "2026-12-09T22:00:00Z"]


def test_candle_requests_ask_for_at_most_five_hours_at_a_time(tmp_path):
    api = FakeApi()
    base = {"v": 1, "ts": "x", "run_id": "1", "code_sha": "c", "rule_sha256": RULE_SHA}
    end = FIXTURE_HOUR
    missing = [end - k * 3600 for k in range(11)]
    lg.build_hours(api, RULE, base, missing, end + 6 * 3600)
    candle_calls = [u for u in api.calls if "BIP-20DEC30-CDE/candles" in u]
    assert len(candle_calls) == 3  # 11 hours in chunks of at most 5
    for url in candle_calls:
        query = dict(p.split("=") for p in url.split("?")[1].split("&"))
        assert query["granularity"] == "ONE_MINUTE" and int(query["end"]) - int(query["start"]) <= 5 * 3600 + 3600


def test_an_empty_hour_is_written_as_closed_only_after_two_hours(tmp_path):
    api = FakeApi()
    api.fut_candles = {"candles": []}
    base = {"v": 1, "ts": "x", "run_id": "1", "code_sha": "c", "rule_sha256": RULE_SHA}
    assert lg.build_hours(api, RULE, base, [FIXTURE_HOUR], FIXTURE_HOUR + 3600) == []
    (closed,) = lg.build_hours(api, RULE, base, [FIXTURE_HOUR], FIXTURE_HOUR + 7200)
    assert closed["bip_n_minutes"] == 0 and closed["bip_close"] is None and closed["proxy_premium"] is None


# ---- files: when something is written ------------------------------------------------------------------------

def test_a_run_that_adds_no_line_leaves_every_file_untouched(tmp_path):
    assert run(tmp_path) == 0
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert run(tmp_path, now=FIXTURE_NOW + 1800) == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_the_month_decides_the_file_names(tmp_path):
    assert run(tmp_path) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["REPORT.md", "samples-2026-12.jsonl", "status.json"]
    api = FakeApi(product=broken(funding_time="2027-01-01T00:00:00Z"))
    assert run(tmp_path, api, now=parse_ts("2027-01-01T00:15:00Z")) == 0
    assert (tmp_path / "samples-2027-01.jsonl").exists()


def test_records_are_append_only(tmp_path):
    assert run(tmp_path) == 0
    before = (tmp_path / "samples-2026-12.jsonl").read_text(encoding="utf-8")
    assert run(tmp_path, FakeApi(product=broken(funding_time="2026-12-09T23:00:00Z")), now=FIXTURE_NOW + 4000) == 0
    assert (tmp_path / "samples-2026-12.jsonl").read_text(encoding="utf-8").startswith(before)


def test_status_json_has_the_window_counts_and_the_gap_list(tmp_path):
    assert run(tmp_path) == 0
    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["last_funding_time"] == "2026-12-09T22:00:00Z" and status["last_sample_ts"] == iso(FIXTURE_NOW)
    assert status["window"] == {"t0": "2026-12-12T00:00:00Z", "t_end": "2027-06-10T00:00:00Z", "state": "shakedown"}
    assert set(status["window_to_date"]) == {"open", "official", "proxy", "unfilled"}
    assert status["gaps"] == [] and status["report_date"] == "2026-12-09" and status["errors_logged"] == 0


# ---- the daily report and its one Telegram line --------------------------------------------------------------

def preload_gap(data):
    """A day with one open hour that has candles but no rate (a gap), written before the run under test."""
    gap_end = FIXTURE_HOUR - 3 * 3600
    (data).mkdir(exist_ok=True)
    hour = {"v": 1, "kind": "hour", "ts": iso(gap_end + 300), "run_id": "1", "code_sha": "c", "rule_sha256": RULE_SHA,
            "hour_end": iso(gap_end), "bip_n_minutes": 60, "bip_close": 50000.0, "bip_high": 50010.0, "bip_low": 49990.0,
            "bip_volume": 1.0, "spot_close": 50000.0, "proxy_premium": None, "proxy_buckets": 0}
    prior = {**hour, "hour_end": iso(gap_end - 3600), "ts": iso(gap_end - 3300)}
    sample = {"v": 1, "kind": "sample", "ts": iso(gap_end - 3300), "run_id": "1", "code_sha": "c", "rule_sha256": RULE_SHA,
              "funding_rate": "0.00001", "funding_time": iso(gap_end - 3600), "margin_overnight_short": "0.25"}
    (data / "samples-2026-12.jsonl").write_text("".join(json.dumps(x) + "\n" for x in (sample, prior, hour)), encoding="utf-8")


def test_the_first_run_of_a_day_with_a_gap_in_the_last_day_sends_one_line(tmp_path):
    preload_gap(tmp_path)
    sent = []
    assert run(tmp_path, notify=sent.append, run_url="https://example.invalid/run/1") == 0
    assert len(sent) == 1 and "gap" in sent[0] and "https://example.invalid/run/1" in sent[0]
    assert "NO CONCLUSION" in (tmp_path / "REPORT.md").read_text(encoding="utf-8")
    # later runs the same UTC day send nothing and leave REPORT.md alone
    report = (tmp_path / "REPORT.md").read_bytes()
    nxt = broken(funding_time="2026-12-09T23:00:00Z")
    assert run(tmp_path, FakeApi(product=nxt), now=FIXTURE_NOW + 4000, notify=sent.append) == 0
    assert len(sent) == 1 and (tmp_path / "REPORT.md").read_bytes() == report


def test_a_day_without_a_gap_sends_nothing_and_a_new_day_regenerates_the_report(tmp_path):
    sent = []
    assert run(tmp_path, notify=sent.append) == 0
    assert sent == []
    day1 = (tmp_path / "REPORT.md").read_text(encoding="utf-8")
    api = FakeApi(product=broken(funding_time="2026-12-10T00:00:00Z", funding_rate="0.000012"))
    assert run(tmp_path, api, now=parse_ts("2026-12-10T00:12:00Z"), notify=sent.append) == 0
    day2 = (tmp_path / "REPORT.md").read_text(encoding="utf-8")
    assert day2 != day1 and "2026-12-10" in day2


def test_a_failing_telegram_send_does_not_fail_the_run(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert lg.telegram_notify("x") is False  # no secrets: skipped, not an error
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr(lg.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert lg.telegram_notify("x") is False


# ---- fail closed ---------------------------------------------------------------------------------------------

def test_with_the_rule_unset_the_logger_writes_nothing_and_exits_2(tmp_path, capsys):
    (tmp_path / "rule.json").write_text(unset_rule_text(), encoding="utf-8")
    assert lg.main(["--data-dir", str(tmp_path / "data"), "--rule", str(tmp_path / "rule.json")]) == 2
    assert "t0_utc" in capsys.readouterr().err
    assert not (tmp_path / "data").exists()
