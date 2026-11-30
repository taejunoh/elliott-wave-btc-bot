from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ewbot.cli import build_parser, main
from ewbot.gtrend import count
from ewbot.gtrend.config import CANDIDATES, END_TS, START_TS
from ewbot.gtrend.data import cache_file
from tests.gtrend.helpers import commit_reports, count_report, flip_path, random_walk

# Run under spawn with a main guard, as the `ewbot` console script is; only the coverage check is off for the short cache.
DRIVER = '''\
import sys
from pathlib import Path

import ewbot.gtrend.data as data
import ewbot.gtrend.holdout as holdout
from ewbot.cli import main

if __name__ == "__main__":
    data.check_coverage = lambda ts: None
    holdout.PROJECT_ROOT = Path(__file__).resolve().parent  # the stage report goes to the throw-away folder, not the project
    sys.exit(main(sys.argv[1:]))
'''


def _cache(tmp_path: Path, df=None) -> Path:
    cache = tmp_path / "cache"
    cache.mkdir()
    (flip_path() if df is None else df).to_parquet(cache_file(cache), index=False)
    return cache


def _code(argv: list[str]) -> int:
    """main's exit code, also when a refusal exits through SystemExit (cli._refuse)."""
    try:
        return main(argv)
    except SystemExit as exc:
        return int(exc.code)


def _at(monkeypatch, root: Path) -> None:
    """``root`` is the project root and the working folder: stage reports are written to <root>/reports/ and read from there."""
    monkeypatch.setattr("ewbot.gtrend.holdout.PROJECT_ROOT", root)
    monkeypatch.chdir(root)


def _git_repo(root: Path) -> None:
    """``root`` as a git repository with one commit (the one-shot lock guard reads the repository's history)."""
    from tests.gtrend.test_holdout import git

    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    (root / "README.md").write_text("x\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "init")


# ----------------------------------------------------------------------------- the parser


def test_the_parser_has_the_four_commands_and_no_option_changes_a_rule_a_window_or_a_bar():
    p = build_parser()
    ns = p.parse_args(["gtrend", "count"])
    assert (ns.cmd, ns.g_cmd) == ("gtrend", "count")
    assert (ns.cache_dir, ns.confirm) == (Path("data/cache"), False)
    assert ns.workers >= 1 and p.parse_args(["gtrend", "count", "--workers", "3"]).workers == 3
    assert set(vars(ns)) == {"cmd", "g_cmd", "cache_dir", "workers", "confirm"}  # no --out: a stage writes one fixed path
    wf = p.parse_args(["gtrend", "walkforward"])
    assert set(vars(wf)) == {"cmd", "g_cmd", "cache_dir", "count_report", "confirm"}
    assert wf.count_report == Path("reports/gtrend-count.json")
    lock = p.parse_args(["gtrend", "holdout", "lock"])
    assert set(vars(lock)) == {"cmd", "g_cmd", "gh_cmd", "cache_dir", "count_report", "walkforward_report"}
    run = p.parse_args(["gtrend", "holdout", "run"])
    assert set(vars(run)) == {"cmd", "g_cmd", "gh_cmd", "cache_dir", "count_report", "walkforward_report", "confirm",
                              "retry_after_technical_failure"}
    assert (run.count_report, run.walkforward_report) == (Path("reports/gtrend-count.json"),
                                                          Path("reports/gtrend-walkforward.json"))
    assert (run.confirm, run.retry_after_technical_failure) == (False, False)
    for stage in (["count"], ["walkforward"], ["holdout", "lock"], ["holdout", "run"]):
        for extra in (["--threshold", "3"], ["--gate", "60"], ["--start", "2018-01-01"], ["--end", "2023-01-01"],
                      ["--n", "20"], ["--candidates", "20,40"], ["--months", "60"], ["--max-missing", "1000"],
                      ["--fee", "0.0005"], ["--risk", "0.01"], ["--lock-path", "x"], ["--last-bar", "1"], ["--out", "x.json"]):
            with pytest.raises(SystemExit):
                p.parse_args(["gtrend", *stage, *extra])


def _gtrend_modules_after_importing(module: str) -> str:
    code = (f"import sys, {module}\n"
            "print(sorted(m for m in sys.modules if m == 'ewbot.gtrend' or m.startswith('ewbot.gtrend.')))")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()


def test_the_cli_loads_gtrend_only_for_gtrend_commands():
    """`ewbot live …` and `ewbot paper …` run with the same modules as before strategy G."""
    assert _gtrend_modules_after_importing("ewbot.cli") == "[]"
    assert "ewbot.gtrend.count" in _gtrend_modules_after_importing("ewbot.gtrend.count")  # non-vacuity


# ----------------------------------------------------------------------------- stage 1


def test_every_stage_needs_the_confirmation(tmp_path, capsys, monkeypatch):
    _at(monkeypatch, tmp_path)
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    monkeypatch.setattr("ewbot.gtrend.holdout.run_holdout", lambda *a, **kw: pytest.fail("stage 3 ran"))
    cache = str(_cache(tmp_path))
    assert _code(["gtrend", "count", "--cache-dir", cache]) == 2
    assert _code(["gtrend", "walkforward", "--cache-dir", cache]) == 2
    assert _code(["gtrend", "holdout", "run", "--cache-dir", cache]) == 2
    assert capsys.readouterr().err.count("re-run with --confirm") == 3
    assert not (tmp_path / "reports").exists()


def test_the_count_writes_the_report_and_prints_the_verdict(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("ewbot.gtrend.data.check_coverage", lambda ts: None)
    seen = {}

    def fake_run(df1h, workers):
        seen["workers"] = workers
        return {n: count.CandidateCount({2019: 84}, 0) for n in CANDIDATES}

    monkeypatch.setattr("ewbot.gtrend.count.run_count", fake_run)
    _git_repo(tmp_path)  # the report's folder is in a repository that has never held the report
    _at(monkeypatch, tmp_path)
    out = tmp_path / "reports" / "gtrend-count.json"
    argv = ["gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path)), "--workers", "3"]
    assert main(argv) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["verdict"] == "PROCEED" and [r["n"] for r in rep["candidates"]] == [20, 40, 55, 100]
    assert rep["stage2_candidates"] == [20, 40, 55, 100] and set(rep["code"]) == {"config.py", "rules.py", "engine.py"}
    assert seen["workers"] == 3
    assert [r["skipped"] for r in rep["candidates"]] == [0, 0, 0, 0] and "a_modules" in rep
    printed = capsys.readouterr().out
    assert "N=20 exit=10: 84 entries, 1.00 per month" in printed
    assert "verdict: PROCEED" in printed and f"json: {out}" in printed


def test_stage_1_does_not_run_a_second_time(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran again"))
    _at(monkeypatch, tmp_path)
    out = tmp_path / "reports" / "gtrend-count.json"
    out.parent.mkdir()
    out.write_text("{}", encoding="utf-8")
    assert _code(["gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path))]) == 2
    assert "it runs once" in capsys.readouterr().err and out.read_text(encoding="utf-8") == "{}"


def test_a_short_cache_is_refused_and_writes_nothing(tmp_path, capsys, monkeypatch):
    _git_repo(tmp_path)
    _at(monkeypatch, tmp_path)
    out = tmp_path / "reports" / "gtrend-count.json"
    assert _code(["gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path))]) == 2
    assert "2017-01-01" in capsys.readouterr().err and not out.exists()


def test_a_missing_cache_says_so_and_nothing_is_fetched(tmp_path, monkeypatch):
    _git_repo(tmp_path)
    _at(monkeypatch, tmp_path)
    none = tmp_path / "none"
    with pytest.raises(SystemExit, match="1h cache not found"):
        main(["gtrend", "count", "--confirm", "--cache-dir", str(none)])
    assert not none.exists()


def test_the_count_runs_engine_workers_under_spawn_with_a_main_guard(tmp_path):
    _git_repo(tmp_path)
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    out = tmp_path / "reports" / "gtrend-count.json"
    argv = [sys.executable, str(driver), "gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path)),
            "--workers", "2"]
    r = subprocess.run(argv, capture_output=True, text=True, timeout=600, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert [(c["n"], c["entries"]) for c in rep["candidates"]] == [(20, 2), (40, 0), (55, 0), (100, 0)]  # hand-computed
    assert rep["median_entries"] == 0 and rep["verdict"] == "STOP" and rep["stage2_candidates"] == []


# ----------------------------------------------------------------------------- stage 2

WALK = random_walk(START_TS, END_TS)


def _stage1(tmp_path: Path, rep: dict | None = None, *, commit: bool = True) -> tuple[Path, Path]:
    """(the cache dir holding the full synthetic window, the stage-1 report written the way the CLI writes it). A repository is
    made in ``tmp_path`` and, with ``commit``, the report is committed in it as ① leaves it (stages 2 and 3 read nothing else)."""
    _git_repo(tmp_path)
    cache = _cache(tmp_path, WALK)
    report = tmp_path / "reports" / "gtrend-count.json"
    report.parent.mkdir()
    report.write_text(json.dumps(count_report(WALK) if rep is None else rep, indent=1), encoding="utf-8")
    if commit:
        commit_reports(tmp_path, report)
    return cache, report


def test_the_walk_forward_reads_the_stage_1_report_writes_its_own_and_runs_once(tmp_path, capsys, monkeypatch):
    cache, report = _stage1(tmp_path)
    _at(monkeypatch, tmp_path)
    out = tmp_path / "reports" / "gtrend-walkforward.json"
    argv = ["gtrend", "walkforward", "--confirm", "--cache-dir", str(cache)]
    assert main(argv) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["kind"] == "ewbot-gtrend-walkforward" and rep["candidates"] == [20, 40, 55, 100]
    import hashlib

    assert rep["count_sha256"] == hashlib.sha256(report.read_bytes()).hexdigest()
    printed = capsys.readouterr().out
    assert f"verdict: {rep['verdict']}" in printed and f"json: {out}" in printed
    assert _code(argv) == 2 and "it runs once" in capsys.readouterr().err


def test_the_walk_forward_is_refused_without_a_passed_stage_1(tmp_path, capsys, monkeypatch):
    cache, report = _stage1(tmp_path)
    _at(monkeypatch, tmp_path)
    out = tmp_path / "reports" / "gtrend-walkforward.json"
    base = ["gtrend", "walkforward", "--confirm", "--cache-dir", str(cache)]
    assert _code([*base, "--count-report", str(tmp_path / "none.json")]) == 2
    assert "comes first" in capsys.readouterr().err
    report.write_text(json.dumps(count_report(WALK, (10, 10, 10, 10))), encoding="utf-8")
    commit_reports(tmp_path, report)
    assert _code([*base, "--count-report", str(report)]) == 2
    assert "did not pass" in capsys.readouterr().err and not out.exists()


def test_stage_2_refuses_a_count_report_made_on_other_strategy_a_modules(tmp_path, capsys, monkeypatch):
    rep = count_report(WALK)
    rep["a_modules"]["risk/sizing.py"] = "0" * 64
    cache, report = _stage1(tmp_path, rep)
    _at(monkeypatch, tmp_path)
    assert _code(["gtrend", "walkforward", "--confirm", "--cache-dir", str(cache), "--count-report", str(report)]) == 2
    assert "risk/sizing.py" in capsys.readouterr().err and not (tmp_path / "reports" / "gtrend-walkforward.json").exists()


def test_stage_2_takes_only_the_committed_stage_1_report_and_reads_no_bar_before_that(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    monkeypatch.setattr("ewbot.cli._g_pre2024", lambda args: pytest.fail("the bars were read"))
    cache, report = _stage1(tmp_path, commit=False)  # on disk only
    _at(monkeypatch, tmp_path)
    argv = ["gtrend", "walkforward", "--confirm", "--cache-dir", str(cache), "--count-report", str(report)]
    assert _code(argv) == 2 and "not committed in git HEAD" in capsys.readouterr().err
    commit_reports(tmp_path, report)
    good = report.read_text(encoding="utf-8")
    report.write_text(good + "\n ", encoding="utf-8")  # modified after its commit: a rerun's report, or an edit
    assert _code(argv) == 2 and "not byte for byte" in capsys.readouterr().err
    other = tmp_path / "reports" / "wf-count.json"  # another path, never committed
    other.write_text(good, encoding="utf-8")
    assert _code([*argv[:-1], str(other)]) == 2 and "not committed in git HEAD" in capsys.readouterr().err
    assert not (tmp_path / "reports" / "gtrend-walkforward.json").exists()


# ----------------------------------------------------------------------------- a stage runs once, also across history


def _commit_then_delete(root: Path, rel: str, *, commit_deletion: bool) -> Path:
    """``rel`` written, force-added and committed, then deleted (the deletion committed or not)."""
    from tests.gtrend.test_holdout import git

    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{}", encoding="utf-8")
    git(root, "add", "-f", rel)
    git(root, "commit", "-q", "-m", "record")
    p.unlink()
    if commit_deletion:
        git(root, "add", "-A", ".")
        git(root, "commit", "-q", "-m", "delete")
    return p


@pytest.mark.parametrize("commit_deletion", [False, True], ids=["deletion-not-committed", "deletion-committed"])
@pytest.mark.parametrize("stage", ["count", "walkforward"])
def test_a_stage_whose_report_was_ever_committed_is_refused_before_any_computation(
        tmp_path, monkeypatch, capsys, stage, commit_deletion):
    _at(monkeypatch, tmp_path)
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.load_count_report", lambda *a, **kw: pytest.fail("a report was read"))
    monkeypatch.setattr("ewbot.cli._g_pre2024", lambda args: pytest.fail("the bars were read"))
    _git_repo(tmp_path)
    out = _commit_then_delete(tmp_path, f"reports/gtrend-{stage}.json", commit_deletion=commit_deletion)
    assert not out.exists()
    assert _code(["gtrend", stage, "--confirm", "--cache-dir", str(tmp_path / "cache")]) == 2
    assert "history" in capsys.readouterr().err and not out.exists()


@pytest.mark.parametrize("stage", ["count", "walkforward"])
def test_a_stage_whose_default_report_exists_is_refused_whatever_else_is_on_disk(tmp_path, monkeypatch, capsys, stage):
    """A rerun cannot be kept by writing its report elsewhere: there is no --out, and the one path the next stage reads is
    the path the guard looks at."""
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    monkeypatch.setattr("ewbot.cli._g_pre2024", lambda args: pytest.fail("the bars were read"))
    _at(monkeypatch, tmp_path)
    report = tmp_path / "reports" / f"gtrend-{stage}.json"
    report.parent.mkdir()
    report.write_text("{}", encoding="utf-8")
    assert _code(["gtrend", stage, "--confirm", "--cache-dir", str(tmp_path / "cache")]) == 2
    assert "it runs once" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["gtrend", stage, "--confirm", "--out", str(tmp_path / "wf2.json")])  # the option is gone


@pytest.mark.parametrize("stage", ["count", "walkforward"])
def test_a_stage_run_from_another_folder_still_looks_at_the_report_path_of_the_project(tmp_path, monkeypatch, capsys, stage):
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    monkeypatch.setattr("ewbot.cli._g_pre2024", lambda args: pytest.fail("the bars were read"))
    _git_repo(tmp_path)
    _commit_then_delete(tmp_path, f"reports/gtrend-{stage}.json", commit_deletion=True)
    (tmp_path / "sub").mkdir()
    _at(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path / "sub")  # a working folder in which that report path was never used
    assert _code(["gtrend", stage, "--confirm", "--cache-dir", str(tmp_path / "cache")]) == 2
    assert "history" in capsys.readouterr().err and not (tmp_path / "sub" / "reports").exists()


@pytest.mark.parametrize("stage", ["count", "walkforward"])
def test_a_stage_that_git_cannot_check_is_refused(tmp_path, monkeypatch, capsys, stage):
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    _at(monkeypatch, tmp_path)
    out = tmp_path / "reports" / f"gtrend-{stage}.json"  # tmp_path is not a repository
    assert _code(["gtrend", stage, "--confirm", "--cache-dir", str(tmp_path / "cache")]) == 2
    assert "history" in capsys.readouterr().err and not out.exists()


# ----------------------------------------------------------------------------- stage 3


def test_the_lock_command_passes_the_clock_the_reports_and_the_fixed_lock_path(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, report = _stage1(tmp_path)
    seen = {}

    def fake_create(pre2024, **kw):
        seen.update(rows=len(pre2024), **kw)
        return {"sha256": "ab" * 32, "n": 40, "last_bar_ts": 1_795_302_000}

    monkeypatch.setattr(gh, "create_lock", fake_create)
    monkeypatch.setattr("ewbot.cli.time.time", lambda: 1_795_305_607.5)
    wf = tmp_path / "wf.json"
    assert main(["gtrend", "holdout", "lock", "--cache-dir", str(cache), "--count-report", str(report),
                 "--walkforward-report", str(wf)]) == 0
    assert seen == {"rows": len(WALK), "now_ts": 1_795_305_607, "count_path": report, "walkforward_path": wf,
                    "lock_path": gh.LOCK_PATH}
    assert gh.LOCK_PATH.name == "holdout-g.lock" and (gh.LOCK_PATH.parent / "pyproject.toml").is_file()
    printed = capsys.readouterr().out
    assert "N=40, last bar 2026-11-21 23:00 UTC" in printed and "Commit it NOW" in printed


def test_the_lock_command_refuses_what_create_lock_refuses(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, report = _stage1(tmp_path)  # create_lock refuses what it cannot check: the lock's folder is a repository with no lock
    monkeypatch.setattr(gh, "LOCK_PATH", tmp_path / "holdout-g.lock")
    assert _code(["gtrend", "holdout", "lock", "--cache-dir", str(cache), "--count-report", str(report),
                  "--walkforward-report", str(tmp_path / "none.json")]) == 2
    assert "comes first" in capsys.readouterr().err and not (tmp_path / "holdout-g.lock").exists()


def test_the_lock_command_refuses_a_report_that_is_not_committed_as_it_is(tmp_path, monkeypatch, capsys):
    """The scenario of a rerun kept under another name: stage 2's report at another path, never committed."""
    from ewbot.gtrend import holdout as gh

    cache, report = _stage1(tmp_path)
    monkeypatch.setattr(gh, "LOCK_PATH", tmp_path / "holdout-g.lock")
    wf2 = tmp_path / "reports" / "wf2.json"
    wf2.write_text("{}", encoding="utf-8")
    argv = ["gtrend", "holdout", "lock", "--cache-dir", str(cache), "--count-report", str(report)]
    assert _code([*argv, "--walkforward-report", str(wf2)]) == 2
    err = capsys.readouterr().err
    assert "stage-2 report" in err and "not committed in git HEAD" in err
    report.write_text(report.read_text(encoding="utf-8") + "\n ", encoding="utf-8")  # the committed stage-1 report, edited
    assert _code([*argv, "--walkforward-report", str(wf2)]) == 2
    assert "not byte for byte" in capsys.readouterr().err and not (tmp_path / "holdout-g.lock").exists()


def test_the_run_command_passes_the_confirmation_and_the_retry_flag(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, _ = _stage1(tmp_path)
    seen = []

    def fake_run(pre2024, **kw):
        seen.append(kw)
        return {"first_run": None}

    monkeypatch.setattr(gh, "run_holdout", fake_run)
    monkeypatch.setattr(gh, "result_lines", lambda lock: ["holdout PASSED"])
    assert main(["gtrend", "holdout", "run", "--confirm", "--cache-dir", str(cache)]) == 0
    assert main(["gtrend", "holdout", "run", "--confirm", "--retry-after-technical-failure", "--cache-dir", str(cache)]) == 0
    reports = {"count_path": Path("reports/gtrend-count.json"), "walkforward_path": Path("reports/gtrend-walkforward.json")}
    assert seen == [{"confirm": True, "cache_dir": cache, **reports, "lock_path": gh.LOCK_PATH, "retry": False},
                    {"confirm": True, "cache_dir": cache, **reports, "lock_path": gh.LOCK_PATH, "retry": True}]
    assert capsys.readouterr().out.count("holdout PASSED") == 2


def test_the_run_command_refuses_without_a_lock(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, _ = _stage1(tmp_path)
    monkeypatch.setattr(gh, "LOCK_PATH", tmp_path / "holdout-g.lock")
    assert _code(["gtrend", "holdout", "run", "--confirm", "--cache-dir", str(cache)]) == 2
    assert "not a valid strategy-G lock" in capsys.readouterr().err
    assert [p.name for p in cache.iterdir()] == ["BTC-USD_1h.parquet"]  # nothing was fetched


def test_the_run_command_hands_the_report_paths_it_is_given_to_the_run(tmp_path, monkeypatch):
    from ewbot.gtrend import holdout as gh

    cache, _ = _stage1(tmp_path)
    seen = []
    monkeypatch.setattr(gh, "run_holdout", lambda pre2024, **kw: seen.append(kw) or {"first_run": None})
    monkeypatch.setattr(gh, "result_lines", lambda lock: [])
    assert main(["gtrend", "holdout", "run", "--confirm", "--cache-dir", str(cache), "--count-report", "a.json",
                 "--walkforward-report", "b.json"]) == 0
    assert (seen[0]["count_path"], seen[0]["walkforward_path"]) == (Path("a.json"), Path("b.json"))


def test_the_run_command_is_refused_on_a_changed_or_wrong_report_before_anything_is_fetched(tmp_path, monkeypatch, capsys):
    """The real run_holdout, a committed throw-away lock: a report that is not the one the lock records ends the run."""
    from ewbot.gtrend import holdout as gh
    from tests.gtrend import test_holdout as th

    root = tmp_path / "repo"
    (root / "reports").mkdir(parents=True)
    _git_repo(root)
    count_path = root / "reports" / "gtrend-count.json"
    wf_path = root / "reports" / "gtrend-walkforward.json"
    count_path.write_text(json.dumps(count_report(th.PRE), indent=1), encoding="utf-8")
    wf_path.write_text(json.dumps(th.walkforward_report(count_path), indent=1), encoding="utf-8")
    commit_reports(root, count_path, wf_path)
    lock = th.locked(root)
    monkeypatch.setattr(gh, "LOCK_PATH", lock)
    monkeypatch.setattr("ewbot.gtrend.data.check_coverage", lambda ts: None)
    cache = _cache(tmp_path, th.PRE)
    base = ["gtrend", "holdout", "run", "--confirm", "--cache-dir", str(cache)]
    reports = ["--count-report", str(count_path), "--walkforward-report", str(wf_path)]
    other = tmp_path / "other.json"
    other.write_text(count_path.read_text(encoding="utf-8"), encoding="utf-8")
    other.write_text(other.read_text(encoding="utf-8") + "\n ", encoding="utf-8")  # same report, other bytes
    for flag, wrong, name in (("--count-report", other, "stage-1"), ("--walkforward-report", other, "stage-2"),
                              ("--count-report", tmp_path / "none.json", "stage-1")):
        argv = [*base, *[x for x in reports], flag, str(wrong)]
        assert _code(argv) == 2
        assert f"the {name} report" in capsys.readouterr().err
    assert [p.name for p in cache.iterdir()] == ["BTC-USD_1h.parquet"]  # nothing was fetched
