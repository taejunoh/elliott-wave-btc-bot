"""scripts/carry_sync.sh against local bare repositories: orphan checkout, commit-when-changed, push retries, rebase."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from .helpers import ROOT

SCRIPT = ROOT / "scripts" / "carry_sync.sh"

PRE_PUSH = r"""#!/usr/bin/env bash
n=$(( $(cat "$HOOK_COUNT" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$HOOK_COUNT"
[ "$n" -gt "${HOOK_FAILS:-0}" ] && exit 0
echo "simulated push failure $n" >&2
exit 1
"""


class World:
    """A bare origin with master, the workflow's master checkout (`work`), the carry worktree path, another writer."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.origin, self.work, self.other = tmp / "origin.git", tmp / "work", tmp / "other"
        self.carry = tmp / "runner-temp" / "carry"
        gitconfig = tmp / "gitconfig"
        gitconfig.write_text("[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = master\n"
                             "[advice]\n\tdetachedHead = false\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=str(gitconfig), GIT_CONFIG_NOSYSTEM="1", CARRY_DIR=str(self.carry),
                        CARRY_PUSH_BACKOFF="0", HOOK_COUNT=str(tmp / "hook-count"))
        self.git(tmp, "init", "-q", "--bare", str(self.origin))
        self.git(tmp, "init", "-q", str(self.work))
        (self.work / "README.md").write_text("code\n", encoding="utf-8")
        self.git(self.work, "add", "README.md")
        self.git(self.work, "commit", "-q", "-m", "code")
        self.git(self.work, "remote", "add", "origin", str(self.origin))
        self.git(self.work, "push", "-q", "origin", "master")
        self.git(tmp, "clone", "-q", str(self.origin), str(self.other))
        self.recompute = tmp / "recompute.sh"
        self.recompute.write_text('#!/usr/bin/env bash\necho "recomputed" >> "$CARRY_DIR/samples.jsonl"\n', encoding="utf-8")

    def git(self, repo: Path, *args: str, check: bool = True) -> str:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=self.env)
        if check:
            assert r.returncode == 0, (args, r.stderr)
        return r.stdout.strip()

    def sync(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.work, capture_output=True, text=True,
                              env={**self.env, **env})

    def push(self, **env: str) -> subprocess.CompletedProcess:
        return self.sync("push", "bash", str(self.recompute), **env)

    def origin_carry(self) -> str:
        return self.git(self.origin, "rev-parse", "-q", "--verify", "refs/heads/carry", check=False)

    def other_writes(self, name: str, text: str, *, append: bool = False) -> None:
        """Another writer's commit on origin's carry branch (the clone is made from a fresh fetch)."""
        self.git(self.other, "fetch", "-q", "origin", "+refs/heads/carry:refs/heads/carry")
        self.git(self.other, "checkout", "-q", "carry")
        with open(self.other / name, "a" if append else "w", encoding="utf-8") as f:
            f.write(text)
        self.git(self.other, "add", name)
        self.git(self.other, "commit", "-q", "-m", "other writer")
        self.git(self.other, "push", "-q", "origin", "HEAD:refs/heads/carry")

    def hook(self, fails: int) -> None:
        hooks = self.tmp / "hooks"
        hooks.mkdir()
        (hooks / "pre-push").write_text(PRE_PUSH, encoding="utf-8")
        (hooks / "pre-push").chmod(0o755)
        self.git(self.work, "config", "core.hooksPath", str(hooks))
        self.env["HOOK_FAILS"] = str(fails)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def write(world: World, name: str, text: str) -> None:
    with open(world.carry / name, "a", encoding="utf-8") as f:
        f.write(text)


def test_checkout_starts_an_orphan_branch_when_origin_has_none(world):
    r = world.sync("checkout")
    assert r.returncode == 0, r.stderr
    assert "orphan" in r.stdout and world.git(world.carry, "branch", "--show-current") == "carry"
    assert world.git(world.carry, "rev-parse", "-q", "--verify", "HEAD", check=False) == ""  # no commit, no parent


def test_checkout_fails_without_starting_a_new_branch_when_origin_is_unreachable(world):
    world.git(world.work, "remote", "set-url", "origin", str(world.tmp / "nowhere.git"))
    r = world.sync("checkout")
    assert r.returncode != 0 and "not starting a new carry branch" in r.stderr and not world.carry.exists()


def test_first_push_creates_origin_carry_as_an_orphan(world):
    assert world.sync("checkout").returncode == 0
    write(world, "samples-2026-12.jsonl", '{"kind":"sample"}\n')
    r = world.push()
    assert r.returncode == 0, r.stderr
    sha = world.origin_carry()
    assert sha and world.git(world.origin, "rev-list", "--count", "carry") == "1"
    assert world.git(world.origin, "show", "carry:samples-2026-12.jsonl") == '{"kind":"sample"}'
    assert world.git(world.origin, "log", "-1", "--format=%s", "carry").startswith("carry: run ")


def test_checkout_of_an_existing_branch_is_shallow_and_a_push_with_no_change_commits_nothing(world):
    world.sync("checkout")
    write(world, "a.jsonl", "1\n")
    world.push()
    before = world.origin_carry()
    (world.tmp / "second").mkdir()
    other = World(world.tmp / "second")  # the next run, on a fresh runner: same origin, new work dir
    other.git(other.work, "remote", "set-url", "origin", str(world.origin))
    r = other.sync("checkout")
    assert r.returncode == 0, r.stderr
    assert other.git(other.carry, "rev-parse", "HEAD") == before
    r = other.push()
    assert r.returncode == 0 and "nothing to push" in r.stdout and world.origin_carry() == before


def test_a_push_that_fails_once_is_retried_with_the_same_commit(world):
    world.sync("checkout")
    write(world, "a.jsonl", "1\n")
    world.hook(fails=1)
    r = world.push()
    assert r.returncode == 0, r.stderr
    assert "push the same commit again" in r.stdout
    assert world.git(world.origin, "rev-list", "--count", "carry") == "1"
    assert (world.tmp / "hook-count").read_text().strip() == "2"


def test_three_failed_pushes_fail_the_step(world):
    world.sync("checkout")
    write(world, "a.jsonl", "1\n")
    world.hook(fails=99)
    r = world.push()
    assert r.returncode != 0 and "push failed 3 times" in r.stderr
    assert (world.tmp / "hook-count").read_text().strip() == "3" and world.origin_carry() == ""


def test_when_origin_moved_our_one_commit_is_rebased_on_top(world):
    world.sync("checkout")
    write(world, "a.jsonl", "1\n")
    world.push()
    world.git(world.work, "fetch", "-q", "--depth=1", "origin", "+refs/heads/carry:refs/remotes/origin/carry")
    write(world, "a.jsonl", "2\n")  # this run's line
    world.other_writes("b.jsonl", "other\n")  # someone else pushed in between
    r = world.push()
    assert r.returncode == 0, r.stderr
    assert "rebase onto it" in r.stdout
    assert world.git(world.origin, "show", "carry:a.jsonl") == "1\n2"
    assert world.git(world.origin, "show", "carry:b.jsonl") == "other"
    assert world.git(world.origin, "rev-list", "--count", "carry") == "3"


def test_a_conflicting_rebase_resets_to_origin_and_runs_the_logger_again(world):
    world.sync("checkout")
    write(world, "a.jsonl", "1\n")
    world.push()
    write(world, "a.jsonl", "mine\n")
    world.other_writes("a.jsonl", "theirs\n", append=True)  # the same file, the same place
    r = world.push()
    assert r.returncode == 0, r.stderr
    assert "rebase conflicted" in r.stdout
    assert world.git(world.origin, "show", "carry:a.jsonl") == "1\ntheirs"  # their line kept
    assert world.git(world.origin, "show", "carry:samples.jsonl") == "recomputed"  # ours made again on top of it


def test_the_script_needs_carry_dir_and_a_known_command(world):
    assert world.sync("push", "true", CARRY_DIR="").returncode != 0
    r = world.sync("frobnicate")
    assert r.returncode != 0 and "usage" in r.stderr
    r = world.sync("push")
    assert r.returncode != 0 and "usage" in r.stderr
