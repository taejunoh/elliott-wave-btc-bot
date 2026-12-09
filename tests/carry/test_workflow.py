"""Static checks of .github/workflows/carry.yml, and the lock step run for real."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest
import yaml

from ewbot.carry import freeze as fz

from .helpers import ROOT, unset_rule_text

WORKFLOW = ROOT / ".github" / "workflows" / "carry.yml"
SECRETS = {"TELEGRAM_BOT_TOKEN": "${{ secrets.TELEGRAM_BOT_TOKEN }}", "TELEGRAM_CHAT_ID": "${{ secrets.TELEGRAM_CHAT_ID }}"}


def wf():
    definition = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return definition, definition["jobs"]["carry"]["steps"]


def step(steps, step_id):
    return next(s for s in steps if s.get("id") == step_id)


def test_triggers_concurrency_permissions_and_runner():
    definition, _ = wf()
    on = definition[True]  # YAML 1.1 reads the bare key `on` as boolean True
    assert on["schedule"] == [{"cron": "12,42 * * * *"}]
    assert on["workflow_run"] == {"workflows": ["paper"], "types": ["completed"], "branches": ["master"]}
    assert "workflow_dispatch" in on and set(on) == {"schedule", "workflow_run", "workflow_dispatch"}
    assert definition["concurrency"] == {"group": "carry", "cancel-in-progress": False}
    assert definition["permissions"] == {"contents": "write"}
    job = definition["jobs"]["carry"]
    assert job["runs-on"] == "ubuntu-24.04" and job["timeout-minutes"] == 8 and "permissions" not in job
    assert "if" not in job  # no repository variable gates it: the lock does


def test_the_lock_check_is_the_first_step_after_the_checkout_and_nothing_logs_before_it():
    _, steps = wf()
    assert steps[0]["uses"] == "actions/checkout@v7" and steps[0]["with"] == {"ref": "master"}
    assert steps[1]["id"] == "lock" and steps[1]["run"] == "python3 -m ewbot.carry.freeze check"
    assert "if" not in steps[1] and "continue-on-error" not in steps[1]  # a failure stops every later step
    later = "\n".join(str(s) for s in steps[2:-1])
    assert "carry.logger" in later
    assert not any("continue-on-error" in s for s in steps)
    assert [s.get("id") for s in steps] == [None, "lock", "checkout-carry", "log", "push"]


def test_standard_library_only_so_no_uv_and_no_python_setup():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "uv " not in text and "setup-uv" not in text and "setup-python" not in text
    assert wf()[0]["jobs"]["carry"]["env"]["PYTHONPATH"] == "src"
    assert [s["uses"] for s in wf()[1] if "uses" in s] == ["actions/checkout@v7"]


def test_the_telegram_secrets_reach_only_the_logging_step():
    definition, steps = wf()
    assert "secrets." not in yaml.safe_dump(definition["jobs"]["carry"].get("env", {}))
    assert [s.get("id") for s in steps if "secrets." in yaml.safe_dump(s)] == ["log"]
    assert {k: v for k, v in step(steps, "log")["env"].items() if "secrets." in v} == SECRETS
    assert WORKFLOW.read_text(encoding="utf-8").count("secrets.") == 2


def test_the_logger_and_the_push_step():
    _, steps = wf()
    log, push = step(steps, "log"), step(steps, "push")
    assert log["run"] == 'python3 -m ewbot.carry.logger --data-dir "$CARRY_DIR"'
    assert log["env"]["CARRY_CODE_SHA"] == "${{ github.sha }}"
    # it runs after a failed log step too (the error line is data) but not after a cancel or a missing checkout
    assert push["if"] == "${{ !cancelled() && steps.checkout-carry.outcome == 'success' }}"
    assert push["run"] == 'bash scripts/carry_sync.sh push python3 -m ewbot.carry.logger --data-dir "$CARRY_DIR"'
    assert "secrets." not in yaml.safe_dump(push)  # a recompute after a conflict never sends Telegram twice
    checkout = step(steps, "checkout-carry")["run"]
    assert 'CARRY_DIR="$RUNNER_TEMP/carry" bash scripts/carry_sync.sh checkout' in checkout
    assert "set -euo pipefail" in checkout


def test_step_timeouts_fit_inside_the_job_and_the_log_step_gets_four_minutes():
    definition, steps = wf()
    assert step(steps, "log")["timeout-minutes"] == 4  # a product call alone can take 82 s, a backfill more
    assert sum(s.get("timeout-minutes", 0) for s in steps) <= definition["jobs"]["carry"]["timeout-minutes"]
    assert all("timeout-minutes" in s for s in steps if "run" in s)


def test_nothing_of_the_strategies_is_touched():
    text = WORKFLOW.read_text(encoding="utf-8")
    for foreign in ("paper_sync.sh", "btc-usd-1h", "ewbot paper", "holdout", "ewbot.paper", "ewbot.live", "data/cache",
                    "refs/heads/paper", "paper-b", "paper-aeth"):
        assert foreign not in text.replace("workflows: [paper]", ""), foreign


@pytest.fixture
def checkout(tmp_path):
    """The workflow's master checkout in miniature: the code (symlinked), the shipped rule, no lock."""
    (tmp_path / "config").mkdir()
    (tmp_path / "src" / "ewbot").mkdir(parents=True)  # copied, not linked: the scripts find their root from __file__
    shutil.copy(ROOT / "src" / "ewbot" / "__init__.py", tmp_path / "src" / "ewbot" / "__init__.py")
    shutil.copytree(ROOT / "src" / "ewbot" / "carry", tmp_path / "src" / "ewbot" / "carry", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / fz.RULE_REL).write_text(unset_rule_text(), encoding="utf-8")
    return tmp_path


def lock_step(checkout):
    """Run the workflow's lock step, as written, in the checkout."""
    command = step(wf()[1], "lock")["run"].replace("python3", sys.executable)
    return subprocess.run(["bash", "-c", command], cwd=checkout, capture_output=True, text=True, env={"PYTHONPATH": "src", "PATH": "/usr/bin:/bin"})


def test_the_lock_step_fails_closed_until_the_rule_is_frozen_then_passes(checkout):
    r = lock_step(checkout)
    assert r.returncode == 1 and "carry.lock is missing" in r.stderr  # no lock: nothing may be logged
    # a lock whose hash matches an unset rule still fails
    (checkout / fz.LOCK_REL).write_text(json.dumps({"rule_sha256": fz.sha256_bytes((checkout / fz.RULE_REL).read_bytes())}))
    assert lock_step(checkout).returncode == 1
    (checkout / fz.LOCK_REL).unlink()
    fz.freeze(checkout, 1_800_000_000)
    r = lock_step(checkout)
    assert r.returncode == 0 and "carry rule OK" in r.stdout, r.stderr


def test_the_lock_step_fails_after_a_one_byte_change_to_the_rule(checkout):
    fz.freeze(checkout, 1_800_000_000)
    assert lock_step(checkout).returncode == 0
    path = checkout / fz.RULE_REL
    path.write_bytes(path.read_bytes().replace(b'"beta": 1.0', b'"beta": 1.1'))
    r = lock_step(checkout)
    assert r.returncode == 1 and "does not match" in r.stderr


def test_the_shipped_tree_passes_the_lock_step_only_once_the_freeze_is_committed():
    """Before the freeze commit (no carry.lock, T0 unset) the first step of a real run fails and no record is written;
    after it the same step passes."""
    r = subprocess.run([sys.executable, "-m", "ewbot.carry.freeze", "check"], cwd=ROOT, capture_output=True, text=True,
                       env={"PYTHONPATH": "src", "PATH": "/usr/bin:/bin"})
    assert r.returncode == (0 if (ROOT / fz.LOCK_REL).exists() else 1), r.stderr
