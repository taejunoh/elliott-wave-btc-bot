"""The freeze script: T0 = the first 00:00 UTC at least 48 h after now, carry.lock, the lock check."""

from __future__ import annotations

import json
import shutil
import pytest

from ewbot.carry import evaluate as ev
from ewbot.carry import freeze as fz
from ewbot.carry.evaluate import iso, parse_ts

from .helpers import ROOT, unset_rule_text


@pytest.fixture
def root(tmp_path):
    """A scratch project root: the shipped rule and the three code files, no lock."""
    (tmp_path / "config").mkdir()
    (tmp_path / fz.RULE_REL).write_text(unset_rule_text(), encoding="utf-8")
    for rel in fz.CODE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    return tmp_path


@pytest.mark.parametrize(("now", "t0"), [
    ("2026-12-09T22:21:30Z", "2026-12-13T00:00:00Z"),  # +54 h = 12-12 04:21 -> next midnight
    ("2026-12-10T18:00:00Z", "2026-12-13T00:00:00Z"),  # exactly 54 h before a midnight counts
    ("2026-12-10T18:00:01Z", "2026-12-14T00:00:00Z"),  # one second late: the next one
    ("2026-12-31T23:59:59Z", "2027-01-04T00:00:00Z"),
])
def test_t0_is_the_first_midnight_at_least_54_hours_ahead_48_for_the_shakedown_and_6_to_merge(now, t0):
    assert fz.first_midnight_after(parse_ts(now)) == parse_ts(t0)


def test_freeze_writes_a_literal_t0_and_the_lock(root):
    now = parse_ts("2026-12-09T22:21:30Z")
    lock = fz.freeze(root, now)
    rule = json.loads((root / fz.RULE_REL).read_text(encoding="utf-8"))
    assert rule["t0_utc"] == "2026-12-13T00:00:00Z" == lock["t0_utc"]
    assert ev.rule_t0(rule) == parse_ts("2026-12-13T00:00:00Z")
    assert rule == {**json.loads((ROOT / fz.RULE_REL).read_text(encoding="utf-8")), "t0_utc": "2026-12-13T00:00:00Z"}
    written = json.loads((root / fz.LOCK_REL).read_text(encoding="utf-8"))
    assert written == lock and written["rule_sha256"] == fz.sha256_bytes((root / fz.RULE_REL).read_bytes())
    assert set(written["code_sha256"]) == set(fz.CODE_FILES)
    assert written["code_sha256"][fz.CODE_FILES[0]] == fz.sha256_bytes((root / fz.CODE_FILES[0]).read_bytes())
    assert written["frozen_at"] == iso(now)
    assert fz.check(root) == written  # a fresh freeze passes its own check


def test_the_rule_changes_only_in_the_t0_line(root):
    before = (root / fz.RULE_REL).read_text(encoding="utf-8")
    fz.freeze(root, parse_ts("2026-12-09T22:21:30Z"))
    after = (root / fz.RULE_REL).read_text(encoding="utf-8")
    assert after == before.replace('"t0_utc": "UNSET"', '"t0_utc": "2026-12-13T00:00:00Z"')


def test_freeze_refuses_when_a_lock_exists_and_changes_nothing(root):
    fz.freeze(root, parse_ts("2026-12-09T22:21:30Z"))
    snapshot = {p: p.read_bytes() for p in (root / fz.RULE_REL, root / fz.LOCK_REL)}
    with pytest.raises(fz.FreezeError, match="frozen already"):
        fz.freeze(root, parse_ts("2027-02-01T00:00:00Z"))
    assert {p: p.read_bytes() for p in snapshot} == snapshot


def test_freeze_refuses_a_rule_that_already_has_a_t0(root):
    path = root / fz.RULE_REL
    path.write_text(path.read_text(encoding="utf-8").replace("UNSET", "2027-01-01T00:00:00Z"), encoding="utf-8")
    with pytest.raises(fz.FreezeError, match="already carries a T0"):
        fz.freeze(root, 0)
    assert not (root / fz.LOCK_REL).exists()


def test_check_fails_without_a_lock(root):
    with pytest.raises(fz.FreezeError, match="missing"):
        fz.check(root)


def test_a_one_byte_change_to_the_rule_fails_the_lock_check(root):
    fz.freeze(root, parse_ts("2026-12-09T22:21:30Z"))
    path = root / fz.RULE_REL
    data = bytearray(path.read_bytes())
    i = data.index(b"0.085")
    data[i + 4] = ord("6")  # 0.085 -> 0.086
    path.write_bytes(bytes(data))
    with pytest.raises(fz.FreezeError, match="does not match"):
        fz.check(root)
    path.write_bytes(path.read_bytes() + b" ")  # a trailing byte counts as well
    with pytest.raises(fz.FreezeError, match="does not match"):
        fz.check(root)


def test_a_code_change_does_not_fail_the_lock_check(root):
    fz.freeze(root, parse_ts("2026-12-09T22:21:30Z"))
    with open(root / fz.CODE_FILES[0], "a", encoding="utf-8") as f:
        f.write("# a bug fix\n")
    fz.check(root)


def test_check_fails_on_a_broken_lock_and_on_an_unset_t0(root):
    (root / fz.LOCK_REL).write_text("{not json", encoding="utf-8")
    with pytest.raises(fz.FreezeError, match="unreadable"):
        fz.check(root)
    lock = {"rule_sha256": fz.sha256_bytes((root / fz.RULE_REL).read_bytes())}  # matches, but T0 is still UNSET
    (root / fz.LOCK_REL).write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(fz.FreezeError, match="t0_utc"):
        fz.check(root)


def test_the_cli_needs_confirm_and_never_freezes_the_shipped_tree_in_these_tests(root, capsys):
    assert fz.main(["freeze", "--root", str(root), "--now", "2026-12-09T22:21:30Z"]) == 0
    assert "dry run" in capsys.readouterr().out and not (root / fz.LOCK_REL).exists()
    assert fz.main(["check", "--root", str(root)]) == 1
    assert fz.main(["freeze", "--root", str(root), "--now", "2026-12-09T22:21:30Z", "--confirm"]) == 0
    assert fz.main(["check", "--root", str(root)]) == 0
    assert fz.main(["freeze", "--root", str(root), "--now", "2026-12-09T22:21:30Z", "--confirm"]) == 1


def test_the_shipped_tree_is_unfrozen_or_frozen_consistently():
    """The freeze runs once, by hand, as the last commit of the branch: before it carry.lock does not exist and the rule
    has no T0 (nothing may be logged); after it the lock matches the rule, T0 is a midnight and the lock was made
    at least 54 h before it."""
    if not (ROOT / fz.LOCK_REL).exists():
        assert json.loads((ROOT / fz.RULE_REL).read_text(encoding="utf-8"))["t0_utc"] == "UNSET"
        with pytest.raises(fz.FreezeError):
            fz.check(ROOT)
        return
    lock = fz.check(ROOT)
    assert ev.rule_t0(ev.load_rule(ROOT / fz.RULE_REL)) - parse_ts(lock["frozen_at"]) >= 54 * 3600
