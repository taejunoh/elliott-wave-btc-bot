"""Strategy-A protection (Plan 9 spec 1, 3, 6): G must not change anything A's paper, live or research depends on, nor the
ended strategies' code. These run in the full suite; tests/paper/test_static.py (run by ci.yml) scans gtrend/ too."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

import ewbot
from ewbot.paper.fingerprint import PROJECT_ROOT, current_fingerprint, is_fingerprinted, tree_files

SRC = Path(ewbot.__file__).resolve().parent
FROZEN_A = "e0435223a3f9f1ef69c79b54541958f9634989b86728da02332f21d298bac5f1"
PROTECTED = (
    "src/ewbot/types.py", "src/ewbot/config.py", "src/ewbot/indicators.py", "src/ewbot/data/",
    "src/ewbot/waves/", "src/ewbot/strategy/", "src/ewbot/engine/", "src/ewbot/execution/", "src/ewbot/risk/",
    "src/ewbot/paper/", "src/ewbot/live/", "src/ewbot/backtest/", "src/ewbot/stratb/", "src/ewbot/paperb/",
    "src/ewbot/aeth/", "holdout.lock", "holdout-aeth.lock", "holdout-b.lock", "aeth-stage1.json", ".github/workflows/",
    "scripts/", "ops/", "deploy/", "uv.lock", "pyproject.toml",
)
G_PATHS = ("src/ewbot/gtrend/", "tests/gtrend/")
MODULES = {"gtrend/__init__.py", "gtrend/config.py", "gtrend/rules.py", "gtrend/engine.py", "gtrend/data.py",
           "gtrend/count.py", "gtrend/research.py", "gtrend/holdout.py"}
FORBIDDEN = {"allow_holdout", "include_holdout", "unlock_2024", "check_before_holdout", "_map_tasks", "_init_worker"}
FOREIGN_PACKAGES = ("ewbot.paper", "ewbot.paperb", "ewbot.live", "ewbot.aeth", "ewbot.stratb", "ewbot.waves", "ewbot.strategy",
                    "ewbot.engine")
A_ARTIFACTS = {"paper.yml", "ci.yml", "holdout.lock", "refs/heads/paper", "origin/paper", "BTC-USD_1h.parquet"}
WRITERS = {"to_parquet", "to_csv", "to_pickle", "write_table", "write_bytes", "write_text", "update_cache", "unlink", "rename",
           "replace"}
NETWORK = {"fetch_1h", "requests", "coinbase_history", "urlopen", "Session"}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(PROJECT_ROOT), *args], capture_output=True, text=True, timeout=60)


def _merge_base() -> str | None:
    """The merge-base with master that is nearest to HEAD: a local master that lags origin/master must not make master's own
    newer commits look like this branch's changes."""
    best: tuple[int, str] | None = None
    for ref in ("origin/master", "master"):
        r = _git("merge-base", "HEAD", ref)
        if r.returncode != 0:
            continue
        base = r.stdout.strip()
        ahead = _git("rev-list", "--count", f"{base}..HEAD")
        if ahead.returncode == 0 and (best is None or int(ahead.stdout) < best[0]):
            best = (int(ahead.stdout), base)
    return None if best is None else best[1]


def _files() -> list[Path]:
    return sorted((SRC / "gtrend").rglob("*.py"))


def _modules():
    for f in _files():
        yield f.relative_to(SRC).as_posix(), ast.parse(f.read_text(encoding="utf-8"), filename=str(f))


def _names(tree: ast.AST) -> set[str]:
    """Every identifier and whole string of a module: names, attributes, keywords, parameters, imports, definitions."""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            out.add(node.arg)
        elif isinstance(node, ast.arg):
            out.add(node.arg)
        elif isinstance(node, ast.alias):
            out.add(node.name.split(".")[-1])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.add(node.value)
    return out


def test_strategy_a_fingerprint_is_unchanged():
    assert current_fingerprint() == FROZEN_A
    assert FROZEN_A.startswith("e0435223a3f9")


def test_gtrend_is_outside_strategy_a_fingerprinted_folders():
    assert not is_fingerprinted("gtrend/x.py") and not is_fingerprinted("gtrend/sub/y.py")
    assert {rel for rel, _ in _modules()} == MODULES
    assert not [p for p in tree_files() if p.startswith("src/ewbot/gtrend/")]


def test_gtrend_work_changes_no_protected_path():
    """Since the merge-base with master (tracked changes and new untracked files): a branch that touches strategy G touches no
    protected path. A branch that does not touch G is not concerned."""
    base = _merge_base()
    if base is None:
        pytest.skip("no master branch in this clone (shallow CI checkout)")
    diff = _git("diff", "--name-only", base)
    new = _git("ls-files", "--others", "--exclude-standard")
    assert diff.returncode == 0 and new.returncode == 0
    changed = set(diff.stdout.split()) | set(new.stdout.split())
    if any(p.startswith(G_PATHS) for p in changed):
        assert sorted(p for p in changed if p.startswith(PROTECTED)) == []


@pytest.mark.parametrize("path", ["src/ewbot/strategy/base.py", "src/ewbot/data/candles.py", "holdout.lock",
                                  ".github/workflows/paper.yml", "src/ewbot/backtest/metrics.py", "src/ewbot/aeth/data.py"])
def test_the_protected_list_catches(path):
    assert path.startswith(PROTECTED)


def test_gtrend_and_strategy_are_different_folders():
    assert not "src/ewbot/gtrend/config.py".startswith(PROTECTED) and not "src/ewbot/cli.py".startswith(PROTECTED)
    assert "holdout-g.lock" not in PROTECTED and not "holdout-g.lock".startswith(PROTECTED)


@pytest.mark.parametrize(
    "src",
    [
        "run(cfg, allow_holdout=True)",
        "load_1h(path, include_holdout=True)",
        "def f(unlock_2024=False): ...",
        "from ewbot.backtest.runner import _map_tasks",
        "import ewbot.backtest.runner as r\nr._init_worker(1)",
        'x = "check_before_holdout"',
    ],
)
def test_the_name_guard_catches(src):
    assert _names(ast.parse(src)) & FORBIDDEN


def test_gtrend_uses_none_of_the_forbidden_names_in_any_form():
    for f in _files():
        text = f.read_text(encoding="utf-8")
        assert not _names(ast.parse(text)) & FORBIDDEN, f.name
        assert not [name for name in FORBIDDEN if name in text], f.name  # comments and docstrings too


def test_only_gtrend_holdout_uses_the_unlock_keyword():
    users = {rel for rel, tree in _modules() if "unlock_holdout_g" in _names(tree)}
    assert users == {"gtrend/holdout.py"}  # == and not <=: the guard looks at a module that does use it


def test_gtrend_reads_candles_only_in_data_py_and_holdout_py():
    readers = {rel for rel, tree in _modules() if "read_parquet" in _names(tree)}
    assert readers == {"gtrend/data.py", "gtrend/holdout.py"}


@pytest.mark.parametrize("src", ["df.to_parquet(p)", "p.write_bytes(b)", "p.unlink()", "update_cache(p)", "os.replace(a, b)"])
def test_the_writer_guard_catches(src):
    assert _names(ast.parse(src)) & WRITERS


def test_only_gtrend_holdout_writes_a_file_and_it_never_names_a_s_cache():
    """A's cache stays as it is: the lock and strategy G's own file of bars are written by holdout.py; the reports by the
    CLI. holdout.py builds its file name with g_cache_file and does not use data.cache_file, A's path."""
    writers = {rel for rel, tree in _modules() if _names(tree) & WRITERS}
    assert writers == {"gtrend/holdout.py"}
    names = _names(ast.parse((SRC / "gtrend" / "holdout.py").read_text(encoding="utf-8")))
    assert "g_cache_file" in names and "cache_file" not in names and "load_btc_1h" not in names


def test_only_gtrend_holdout_can_reach_the_network():
    users = {rel for rel, tree in _modules() if _names(tree) & NETWORK}
    assert users == {"gtrend/holdout.py"}


def test_gtrend_imports_no_runtime_no_waves_and_no_strategy_code():
    seen: set[str] = set()
    for rel, tree in _modules():
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        seen |= mods
        assert not [m for m in mods if m.startswith(FOREIGN_PACKAGES)], rel
    assert {"ewbot.execution.costs", "ewbot.risk.sizing", "ewbot.data.candles", "ewbot.indicators",
            "ewbot.backtest.metrics", "ewbot.backtest.benchmarks", "ewbot.backtest.walkforward"} <= seen  # imported only


def test_the_lock_records_every_strategy_a_module_gtrend_imports():
    from ewbot.gtrend.holdout import A_MODULES

    imported: set[str] = set()
    for _, tree in _modules():
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("ewbot.") and not (n.module or "").startswith(
                    "ewbot.gtrend"):
                imported.add((n.module or "")[len("ewbot."):].replace(".", "/") + ".py")
    assert imported == set(A_MODULES)
    assert all((SRC / rel).is_file() for rel in A_MODULES)


def test_gtrend_never_names_strategy_a_runtime_artifacts():
    for rel, tree in _modules():
        assert not _names(tree) & A_ARTIFACTS, rel
