"""Freeze the carry rule, once (docs/carry.md), and check the freeze before every logging run.

    python -m ewbot.carry.freeze freeze [--confirm]   set T0, write carry.lock; refuses if carry.lock exists
    python -m ewbot.carry.freeze check                exit 0 only if config/carry-rule.json matches carry.lock

T0 = the first 00:00 UTC at least 54 h after now (48 h of shakedown, 6 h to merge), written into config/carry-rule.json as a literal. carry.lock holds
the rule's sha256 and the sha256 of the three code files (logger.py, proxy.py, evaluate.py). The workflow checks only
the rule: code hashes may change for bug fixes (logged in docs/carry.md), the rule hash may not.
Standard library only."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from ewbot.carry.evaluate import RuleUnset, iso, rule_t0

ROOT = Path(__file__).resolve().parents[3]
RULE_REL = "config/carry-rule.json"
LOCK_REL = "carry.lock"
CODE_FILES = ("src/ewbot/carry/logger.py", "src/ewbot/carry/proxy.py", "src/ewbot/carry/evaluate.py")
PLACEHOLDER = '"t0_utc": "UNSET"'
LEAD_SECONDS = 54 * 3600  # 48 h of shakedown before T0 + 6 h to merge the freeze commit
DAY = 86400


class FreezeError(Exception):
    """The freeze is refused, or the lock does not match the rule."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def first_midnight_after(now: int, lead: int = LEAD_SECONDS) -> int:
    """The first 00:00 UTC (unix seconds) at least `lead` seconds after `now`; exactly at the lead counts."""
    t = now + lead
    return -(-t // DAY) * DAY


def freeze(root: Path, now: int) -> dict:
    """Write T0 into the rule and carry.lock. Refuses when carry.lock exists or the rule already has a T0."""
    root = Path(root)
    rule_path, lock_path = root / RULE_REL, root / LOCK_REL
    if lock_path.exists():
        raise FreezeError(f"{LOCK_REL} exists: the rule is frozen already")
    text = rule_path.read_text(encoding="utf-8")
    try:
        rule_t0(json.loads(text))
    except RuleUnset:
        pass
    else:
        raise FreezeError(f"{RULE_REL} already carries a T0")
    if text.count(PLACEHOLDER) != 1:
        raise FreezeError(f"{RULE_REL} must contain {PLACEHOLDER} exactly once")
    t0 = first_midnight_after(now)
    new_text = text.replace(PLACEHOLDER, f'"t0_utc": "{iso(t0)}"')
    lock = {
        "version": 1,
        "frozen_at": iso(now),
        "t0_utc": iso(t0),
        "rule_sha256": sha256_bytes(new_text.encode("utf-8")),
        "code_sha256": {rel: sha256_bytes((root / rel).read_bytes()) for rel in CODE_FILES},
    }
    rule_path.write_text(new_text, encoding="utf-8")
    try:
        with open(lock_path, "x", encoding="utf-8") as f:
            f.write(json.dumps(lock, indent=2) + "\n")
    except OSError:
        rule_path.write_text(text, encoding="utf-8")
        raise
    return lock


def check(root: Path) -> dict:
    """The lock, when carry.lock exists, parses, matches the rule's sha256 and the rule has its T0."""
    root = Path(root)
    lock_path = root / LOCK_REL
    if not lock_path.exists():
        raise FreezeError(f"{LOCK_REL} is missing: the rule is not frozen, nothing may be logged")
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        locked = lock["rule_sha256"]
    except (ValueError, KeyError, TypeError) as e:
        raise FreezeError(f"{LOCK_REL} is unreadable: {e}") from None
    actual = sha256_bytes((root / RULE_REL).read_bytes())
    if actual != locked:
        raise FreezeError(f"{RULE_REL} sha256 {actual} does not match {LOCK_REL} ({locked})")
    try:
        rule_t0(json.loads((root / RULE_REL).read_text(encoding="utf-8")))
    except RuleUnset as e:
        raise FreezeError(str(e)) from None
    return lock


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ewbot.carry.freeze")
    ap.add_argument("command", choices=["freeze", "check"])
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--confirm", action="store_true", help="freeze: actually write the rule and the lock")
    ap.add_argument("--now", help="freeze: ISO time to freeze at (default: now)")
    args = ap.parse_args(argv)
    try:
        if args.command == "check":
            lock = check(args.root)
            print(f"carry rule OK: sha256 {lock['rule_sha256'][:12]}, T0 {lock['t0_utc']}")
            return 0
        now = int(datetime.fromisoformat(args.now.replace("Z", "+00:00")).timestamp()) if args.now \
            else int(datetime.now(UTC).timestamp())
        if not args.confirm:
            print(f"dry run: T0 would be {iso(first_midnight_after(now))}; add --confirm to freeze")
            return 0
        lock = freeze(args.root, now)
        print(f"frozen: T0 {lock['t0_utc']}, rule sha256 {lock['rule_sha256']}; commit {RULE_REL} and {LOCK_REL} to master")
        return 0
    except (FreezeError, OSError) as e:
        print(f"carry freeze: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
