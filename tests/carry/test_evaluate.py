"""The frozen rule on golden records, the no-peeking report, and the single look's refusals."""

from __future__ import annotations

import re

import pytest

from ewbot.carry import evaluate as ev
from ewbot.carry.evaluate import Records, iso, parse_ts

from .helpers import RULE_SHA, T0, golden, hour_line, rule_with_t0, sample_line, until, write_records, unset_rule_text

H = 3600
RULE = rule_with_t0()
T_END = ev.rule_t_end(RULE)


def run(rec, rule=RULE, **kw):
    return ev.evaluate(rule, rec, test_only=True, **kw)


# ---- 6: the golden evaluator ---------------------------------------------------------------------------------

def test_golden_four_thousand_hours_of_two_bp_funding():
    res = run(golden(RULE))
    assert res.open_hours == res.official_hours == 4320
    assert res.gross == pytest.approx(43.20)
    assert res.round_trip == pytest.approx(11.14)
    assert res.basis == pytest.approx(0.0)
    assert res.pi == pytest.approx(32.06)
    assert res.capital == pytest.approx(1125.0)
    assert res.r == pytest.approx(0.0578, abs=5e-5)
    assert len(res.blocks) == 6 and all(b["pi"] > 0 for b in res.blocks)
    assert [round(b["gross"], 2) for b in res.blocks] == [7.20] * 6
    assert res.events == [] and res.verdict == "INCONCLUSIVE"


# ---- 4: gaps -------------------------------------------------------------------------------------------------

def test_an_open_hour_without_an_official_rate_is_a_gap_and_a_candle_less_hour_is_not():
    open_gap, closed = T0 + 5 * H, T0 + 6 * H
    rec = Records(hours=[hour_line(T0 + k * H) for k in range(0, 5)] + [hour_line(open_gap), hour_line(closed, n=0)],
                  samples=[sample_line(T0 + k * H) for k in range(0, 5)])
    rows, _, _ = ev.build_rows(RULE, rec, closed, closed + 10 * H)
    gap_hours = [g["hour_end"] for g in ev.gaps(rows)]
    assert gap_hours == [iso(open_gap)]
    assert ev.gaps(rows)[0]["filled_by"] is None  # no proxy: charged 0
    assert next(r for r in rows if r.end == closed).closed
    by_end = {r.end: r for r in rows}
    assert by_end[open_gap].open and by_end[open_gap].used == 0.0 and by_end[open_gap].source == "none"


def test_an_hour_with_a_rate_is_open_even_without_candles():
    end = T0 + H
    rec = Records(hours=[hour_line(T0), hour_line(end, n=0)], samples=[sample_line(end)])
    rows, _, _ = ev.build_rows(RULE, rec, end, end)
    assert not rows[-1].closed and rows[-1].source == "official"


def test_a_missing_hour_line_is_a_gap_only_once_it_is_old_enough_to_be_lost():
    end = T0 + H
    rec = Records(hours=[hour_line(T0)], samples=[sample_line(T0)])
    rows, _, _ = ev.build_rows(RULE, rec, end, T0)  # settled only up to T0: the hour may still be coming
    assert rows[-1].pending and not rows[-1].open and ev.gaps(rows) == []
    rows, _, _ = ev.build_rows(RULE, rec, end, end)
    assert not rows[-1].pending and [g["hour_end"] for g in ev.gaps(rows)] == [iso(end)]


def test_a_revised_rate_replaces_the_first_sighting():
    end = T0 + H
    rec = Records(hours=[hour_line(T0), hour_line(end)],
                  samples=[sample_line(end, "0.00001"), sample_line(end, "0.00003", revised=True)])
    rows, _, _ = ev.build_rows(RULE, rec, end, end)
    assert rows[-1].used == pytest.approx(0.00003)


# ---- the proxy as a filler -----------------------------------------------------------------------------------

def proxy_records(offset: float) -> Records:
    """Hours T0..T0+9h, official 0.00002 for 1..8; hour 9 has a premium but no official rate. Premiums are chosen
    so the proxy of every official hour is within `offset` of the official rate."""
    rec = Records()
    for k in range(0, 10):
        end = T0 + k * H
        premium = (0.00002 + offset - 0.25 * 0.00002) / 0.75  # makes proxy = official + offset, previous = official
        rec.hours.append(hour_line(end, premium=premium))
        if 1 <= k <= 8:
            rec.samples.append(sample_line(end))
    return rec


def test_the_proxy_fills_an_open_gap_when_it_tracks_the_official_rate():
    rows, ok, median = ev.build_rows(RULE, proxy_records(1e-6), T0 + 9 * H, T0 + 9 * H)
    assert ok and median == pytest.approx(1e-6)
    assert rows[-1].source == "proxy" and rows[-1].used == pytest.approx(0.00002 + 1e-6)
    assert ev.gaps(rows)[-1]["filled_by"] == "proxy"


def test_the_proxy_does_not_count_when_its_median_error_is_over_the_limit():
    rows, ok, median = ev.build_rows(RULE, proxy_records(5e-6), T0 + 9 * H, T0 + 9 * H)
    assert not ok and median > 2e-6
    assert rows[-1].source == "none" and rows[-1].used == 0.0  # counts as unfilled


def test_the_proxy_with_nothing_to_compare_against_is_unproven():
    rec = Records(hours=[hour_line(T0, premium=0.0001), hour_line(T0 + H, premium=0.0001)])
    rows, ok, median = ev.build_rows(RULE, rec, T0 + H, T0 + H)
    assert not ok and median is None and rows[-1].source == "none"


# ---- 9 and 11: forced events and a bad block ----------------------------------------------------------------

def test_an_85_percent_price_path_forces_one_re_margin_and_raises_c():
    def price(k):  # flat, then +85% over ten hours, then flat
        return 50000.0 * (1 + 0.85 * min(1.0, max(0, k - 1000) / 10))
    res = run(golden(RULE, price=price))
    assert len(res.events) == 1
    high = res.events[0]["high"]
    assert high > 50000 * 2.25 / 1.25 and high <= 50000 * 1.85
    c_fut, c_spot = 0.00114 + 0.0005, 0.0090 + 0.0005
    assert res.event_cost == pytest.approx(2 * (c_fut + c_spot) * 0.01 * high)
    assert res.capital == pytest.approx((1 + 0.25 + 1.0) * 0.01 * high) and res.capital > 1125
    flat = run(golden(RULE))
    gross_check = res.gross - flat.gross  # the price rise also raises g_h; the event cost is a separate charge
    assert res.pi == pytest.approx(res.gross + res.basis - res.round_trip - res.event_cost)
    assert gross_check > 0
    block = next(b for b in res.blocks if b["event_cost"])
    assert block["j"] == 1 and block["event_cost"] == pytest.approx(res.event_cost)


def test_a_price_that_stays_under_the_margin_line_forces_nothing():
    assert run(golden(RULE, price=lambda k: 50000.0 * (1.79 if k > 100 else 1.0))).events == []


def test_a_block_of_negative_rates_has_a_negative_pi():
    res = run(golden(RULE, rate_of=lambda k: "-0.00005" if 1440 < k <= 2160 else "0.00005"))
    assert res.blocks[2]["pi"] < 0
    assert all(b["pi"] > 0 for j, b in enumerate(res.blocks) if j != 2)
    assert res.blocks[2]["gross"] == pytest.approx(-0.00005 * 0.01 * 50000 * 720)


# ---- verdict order -------------------------------------------------------------------------------------------

def test_a_strong_carry_is_go_and_a_weak_one_is_stop():
    assert run(golden(RULE, rate="0.00006")).verdict == "GO"  # R ~ 0.19
    stop = run(golden(RULE, rate="0.000005"))
    assert stop.verdict == "STOP" and stop.r < 0.0437


def test_stop_when_two_blocks_or_fewer_are_positive_even_with_a_high_r():
    res = run(golden(RULE, rate_of=lambda k: "0.00025" if k <= 1440 else "-0.00001"))
    assert res.r > 0.085 and sum(b["pi"] > 0 for b in res.blocks) == 2
    assert res.verdict == "STOP"


def test_go_needs_four_positive_blocks():
    res = run(golden(RULE, rate_of=lambda k: "0.00015" if k <= 2880 else "-0.00001"))
    assert sum(b["pi"] > 0 for b in res.blocks) == 4 and res.r >= 0.085
    assert res.verdict == "GO"
    res = run(golden(RULE, rate_of=lambda k: "0.00022" if k <= 2160 else "-0.00001"))
    assert sum(b["pi"] > 0 for b in res.blocks) == 3 and res.r >= 0.085
    assert res.verdict == "INCONCLUSIVE"


def test_low_official_coverage_is_inconclusive_before_stop_or_go():
    rec = golden(RULE, rate="0.00006")
    rec.samples = [s for i, s in enumerate(rec.samples) if i % 10 != 0][: len(rec.samples)]  # 10% of the rates lost
    res = run(rec)
    assert res.verdict == "INCONCLUSIVE" and res.reasons[0].startswith("data:")


def test_one_thin_block_is_inconclusive_even_when_the_overall_coverage_is_fine():
    rec = golden(RULE, rate="0.00006")
    drop = {iso(T0 + k * H) for k in range(1, 100)}  # 99 of the first block's 720 hours: 86% there, 97.7% overall
    rec.samples = [s for s in rec.samples if s["funding_time"] not in drop]
    res = run(rec)
    assert res.verdict == "INCONCLUSIVE" and "block(s) [1]" in res.reasons[0]


@pytest.mark.parametrize("field, value", [("funding_interval", "1800s"), ("contract_size", "0.1")])
def test_a_structural_change_is_inconclusive_first(field, value):
    rec = golden(RULE, rate="0.00006")
    rec.samples[500][field] = value
    res = run(rec)
    assert res.verdict == "INCONCLUSIVE" and res.reasons[0].startswith("structural:") and field in res.reasons[0]


def test_a_halt_over_24_hours_or_a_declared_formula_change_is_inconclusive():
    rec = golden(RULE, rate="0.00006")
    closed = {iso(T0 + k * H) for k in range(300, 326)}  # 26 closed hours in a row
    rec.hours = [hour_line(parse_ts(h["hour_end"]), n=0) if h["hour_end"] in closed else h for h in rec.hours]
    rec.samples = [s for s in rec.samples if s["funding_time"] not in closed]
    res = run(rec)
    assert res.longest_halt == 26 and res.verdict == "INCONCLUSIVE" and "halt" in res.reasons[0]
    assert run(golden(RULE, rate="0.00006"), formula_change=True).verdict == "INCONCLUSIVE"
    short = {iso(T0 + k * H) for k in range(300, 324)}  # a 24 h halt is allowed
    rec = golden(RULE, rate="0.00006")
    rec.hours = [hour_line(parse_ts(h["hour_end"]), n=0) if h["hour_end"] in short else h for h in rec.hours]
    rec.samples = [s for s in rec.samples if s["funding_time"] not in short]
    assert run(rec).verdict == "GO"


# ---- 7: no peeking -------------------------------------------------------------------------------------------

def test_before_t_end_the_report_says_no_conclusion_and_never_shows_r_or_a_verdict():
    rec = golden(RULE, rate="0.00006")
    for now in (T0 - 5 * H, T0 + 40 * 86400, T_END - 3 * H):
        text = ev.render_report(RULE, until(rec, now), now)
        assert f"NO CONCLUSION — single look on {iso(T_END)}" in text
        assert not re.search(r"\bR\b|GO|STOP|INCONCLUSIVE|verdict|VERDICT|Pi\b", text), text
        assert "| gross $ per contract |" in text and "official coverage" in text
    mid = ev.render_report(RULE, until(rec, T0 + 40 * 86400), T0 + 40 * 86400)
    assert "| 1 | 720 | 720 | 0 | 0 | 100.0% | 0.600 bp/h | 21.60 |" in mid  # block 1 is complete: 720 h x 0.00006 x 0.01 x 50,000
    assert "| 3 | 0 | 0 | 0 | 0 | 0.0% | 0.000 bp/h | 0.00 |" in mid


def test_after_t_end_the_report_points_to_the_manual_step_and_still_shows_no_verdict():
    text = ev.render_report(RULE, golden(RULE), T_END + 3 * H)
    assert "NO CONCLUSION" in text and "manual step" in text
    assert not re.search(r"\bR\b|GO|STOP|INCONCLUSIVE", text)
    assert "see VERDICT.md" in ev.render_report(RULE, golden(RULE), T_END + 3 * H, verdict_written=True)


def test_the_report_before_any_record_does_not_fail():
    text = ev.render_report(RULE, Records(), T0 - 100 * H)
    assert "no shakedown hours logged yet" in text


def shake(first=-49, last=0, *, no_rate=(), closed=(), late_by=0):
    """Hour lines for hour_end T0+first*H .. T0+last*H (a sample for each except `no_rate`; a `closed` hour has no
    candle and no rate). The first record is written `late_by` seconds later than usual."""
    rec = Records()
    for k in range(first, last + 1):
        end = T0 + k * H
        shift = late_by if k == first else 0
        if k in closed:
            rec.hours.append(hour_line(end, n=0, ts=end + 300 + shift))
            continue
        rec.hours.append(hour_line(end, premium=0.0001, ts=end + 300 + shift))
        if k > first and k not in no_rate:
            rec.samples.append(sample_line(end, "0.0001"))
    return rec


def sd_of(rec):
    rows, _, _ = ev.build_rows(RULE, rec, T0, T0)
    return ev.shakedown(RULE, rec, rows)


def test_shakedown_passes_with_all_48_hours_logged_and_at_most_one_rate_missing():
    sd = sd_of(shake(no_rate={-20}))
    assert (sd["expected"], sd["official"], sd["closed"]) == (48, 47, 0)
    assert sd["official_ok"] and sd["one_funding_time_per_hour"] and sd["started_in_time"] and sd["proxy_ok"]
    assert sd["accepted"] and sd["proxy_median_error"] < 2e-6
    assert not sd_of(shake(no_rate={-20, -21}))["official_ok"]  # two missing


def test_shakedown_does_not_pass_on_fewer_than_48_logged_hours():
    for first in (-10, -46, -47):  # logging started at T0-10h, T0-46h, T0-47h: the earlier hours have no row
        sd = sd_of(shake(first=first))
        assert sd["expected"] == 48 and not sd["accepted"], first
        assert not sd["started_in_time"], first
    for first in (-10, -46):
        assert not sd_of(shake(first=first))["official_ok"], first
    assert sd_of(shake(first=-10))["official"] == 10


def test_shakedown_fails_when_logging_started_after_t0_minus_48h_even_with_every_hour_present():
    late = shake(late_by=2 * H)  # all 48 hours present, but the earliest record was written after T0 - 48 h
    sd = sd_of(late)
    assert sd["official_ok"] and not sd["started_in_time"] and not sd["accepted"]
    assert sd["first_record_ts"] == T0 - 48 * H + 300


def test_shakedown_closed_hours_are_excluded_but_cannot_hide_missing_rates():
    sd = sd_of(shake(closed={-30, -29, -28}))
    assert (sd["expected"], sd["closed"], sd["official"]) == (45, 3, 45) and sd["accepted"]
    sd = sd_of(shake(closed={-30, -29, -28}, no_rate={-5, -6}))
    assert sd["expected"] == 45 and sd["official"] == 43 and not sd["official_ok"]


def test_the_report_shows_the_first_record_next_to_t0_minus_48h_and_says_when_the_shakedown_fails():
    rec = shake(first=-10)
    text = ev.render_report(RULE, rec, T0 + H)
    assert f"first record {iso(T0 - 10 * H + 300)}" in text and f"T0 - 48 h {iso(T0 - 48 * H)}" in text
    assert "NOT ok" in text and "logging started after" in text
    ok = ev.render_report(RULE, shake(), T0 + H)
    assert f"first record {iso(T0 - 49 * H + 300)}" in ok and "NOT ok" not in ok and "ACCEPTED" in ok


def test_status_counts_the_window_to_date_and_lists_gaps():
    rec = golden(RULE)
    rec.samples = [s for s in rec.samples if s["funding_time"] != iso(T0 + 5 * H)]
    status = ev.build_status(RULE, until(rec, T0 + 30 * H), T0 + 30 * H)
    assert status["window"]["state"] == "open" and status["last_funding_time"] == iso(T0 + 29 * H)
    assert status["window_to_date"] == {"open": 29, "official": 28, "proxy": 0, "unfilled": 1}
    # (the golden records carry no rate for the hour that ends at T0 itself: a shakedown-side gap)
    assert status["gaps"] == [{"hour_end": iso(T0), "filled_by": None}, {"hour_end": iso(T0 + 5 * H), "filled_by": None}]


# ---- the single look -----------------------------------------------------------------------------------------

@pytest.fixture
def data(tmp_path):
    write_records(tmp_path, golden(RULE))
    return tmp_path


def look(data, **kw):
    args = dict(rule_sha256=RULE_SHA, lock_commit_ts=T0 - 10 * 86400, now=T_END + 3 * H)
    return ev.write_verdict(data, RULE, **{**args, **kw})


def test_the_verdict_refuses_before_t_end_plus_two_hours(data):
    for now in (T0, T_END, T_END + 2 * H - 1):
        with pytest.raises(ev.Refused, match="too early"):
            look(data, now=now)
    assert not (data / "VERDICT.md").exists()


def test_the_verdict_is_written_once_with_the_golden_numbers_and_three_sensitivity_lines(data):
    path = look(data)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Carry verdict: INCONCLUSIVE")
    assert "R 5.78%" in text and "Pi $32.06" in text and "C $1125.00" in text and "RT $11.14" in text
    sens = text.split("## Sensitivity")[1]
    assert sens.count("\n- ") == 3
    assert "spot maker 0.50%: R 5.8" in sens or "spot maker 0.50%: R 6." in sens
    assert "beta 0.5: R" in sens and "amortised over 12 months: R" in sens
    spot_maker = float(re.search(r"spot maker 0.50%: R ([\d.]+)%", sens).group(1))
    assert spot_maker > 5.78  # cheaper spot leg
    amortised = float(re.search(r"12 months: R ([\d.]+)%", sens).group(1))
    assert amortised > 5.78
    beta_half = float(re.search(r"beta 0.5: R ([\d.]+)%", sens).group(1))
    assert beta_half > 5.78  # smaller C
    with pytest.raises(ev.Refused, match="already exists"):
        look(data)
    assert path.read_text(encoding="utf-8") == text


def test_the_verdict_refuses_a_foreign_rule_hash_in_the_window(data):
    rec = golden(RULE)
    rec.hours[100]["rule_sha256"] = "b" * 64
    import shutil
    shutil.rmtree(data)
    write_records(data, rec)
    with pytest.raises(ev.Refused, match="another rule_sha256"):
        look(data)


def test_a_foreign_hash_before_t0_does_not_count(data):
    rec = golden(RULE)
    rec.hours[0]["rule_sha256"] = "b" * 64  # hour_end T0, written at T0 + 300 s: in the window -> counts
    rec.hours[0]["ts"] = iso(T0 - 100 * H)  # written during the shakedown: does not
    import shutil
    shutil.rmtree(data)
    write_records(data, rec)
    look(data, lock_commit_ts=T0 - 200 * H)


def test_the_mixed_rule_check_also_selects_by_funding_time_and_hour_end(tmp_path):
    for kind, key in (("hours", "hour_end"), ("samples", "funding_time")):
        rec = golden(RULE)
        victim = getattr(rec, kind)[100]  # an hour of the window, written (say) before T0 under another rule
        assert T0 < parse_ts(victim[key]) <= T_END
        victim["rule_sha256"] = "b" * 64
        victim["ts"] = iso(T0 - 100 * H)
        target = tmp_path / kind
        write_records(target, rec)
        with pytest.raises(ev.Refused, match="another rule_sha256"):
            look(target)


def test_r_and_pi_are_not_computed_before_t_end_plus_two_hours_unless_a_test_flag_says_so():
    rec = golden(RULE)
    rows, _, _ = ev.build_rows(RULE, rec, T_END, T_END)
    for now in (None, T0, T_END, T_END + 2 * H - 1):
        with pytest.raises(ev.Refused, match="before T_end"):
            ev.simulate(RULE, rows, now=now)
        with pytest.raises(ev.Refused, match="before T_end"):
            ev.evaluate(RULE, rec, now=now)
    assert ev.simulate(RULE, rows, now=T_END + 2 * H).r == pytest.approx(ev.simulate(RULE, rows, test_only=True).r)
    assert ev.evaluate(RULE, rec, now=T_END + 2 * H).verdict == "INCONCLUSIVE"


@pytest.mark.parametrize("lock_ts", [T0 - 40 * H - 1 + 40 * H, T0 + 5 * H, T0 + 10 ** 6])
def test_the_verdict_refuses_when_the_lock_is_not_older_than_the_first_record(data, lock_ts):
    first = min(ev.read_records(data).all_ts())
    with pytest.raises(ev.Refused, match="not older"):
        look(data, lock_commit_ts=max(first, lock_ts))


def test_the_verdict_refuses_when_the_newest_record_is_older_than_t_end_plus_two_hours(tmp_path):
    write_records(tmp_path, golden(RULE, tail=0))  # last record at T_end + 300 s
    with pytest.raises(ev.Refused, match="newest record"):
        look(tmp_path)


def test_the_verdict_refuses_an_empty_data_dir(tmp_path):
    with pytest.raises(ev.Refused, match="no records"):
        look(tmp_path)


def test_the_sensitivity_lines_do_not_change_the_verdict(data):
    rec = ev.read_records(data)
    base = ev.evaluate(RULE, rec, test_only=True)
    rows, _, _ = ev.build_rows(RULE, rec, T_END, T_END)
    for kw in ({"c_spot_fee": 0.005}, {"beta": 0.5}, {"cost_scale": 180 / 365}):
        ev.simulate(RULE, rows, test_only=True, **kw)
    again = ev.evaluate(RULE, rec, test_only=True)
    assert again.verdict == base.verdict and again.pi == base.pi


def test_the_cli_refuses_an_unset_rule(tmp_path, capsys):
    (tmp_path / "rule.json").write_text(unset_rule_text(), encoding="utf-8")
    assert ev.main(["report", "--data-dir", str(tmp_path), "--rule", str(tmp_path / "rule.json")]) == 1
    assert "t0_utc" in capsys.readouterr().err
