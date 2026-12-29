"""Test h1a judge, including run probe uses explicit judge source."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent


def _init_repo(repo: Path) -> None:
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")


def _git(repo: Path, *args: str) -> str:
    result = run_tool(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def test_run_probe_uses_explicit_judge_source(tmp_path: Path) -> None:
    source = tmp_path / "base_judge.py"
    source.write_text("MARKER = 'base'\n", encoding="utf-8")
    (tmp_path / "_c5t_pytest_probe.py").write_text("EVIL = True\n", encoding="utf-8")
    seen: list[tuple[str, list[str]]] = []

    def runner(command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
        parts = os.environ["PYTHONPATH"].split(os.pathsep)
        plugin_dir = Path(parts[0])
        plugins = list(plugin_dir.glob("_c5t_pytest_probe_*.py"))
        assert len(plugins) == 1
        seen.append((plugins[0].read_text(encoding="utf-8"), parts[:2]))
        Path(os.environ["C5T_PROBE_JSON"]).write_text(
            '{"exitstatus": 0, "tests": [], "passed": [], "origins": {}}',
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0)

    results = intent._run_probe(["pytest"], tmp_path, runner, [], plugin_source=source)
    assert seen == [("MARKER = 'base'\n", [Path(seen[0][1][0]).as_posix(), tmp_path.as_posix()])]
    assert results[0][0] == 0


def test_base_probe_source_reads_the_base_commit(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    package = repo / "src/c5t/verification/loop"
    package.mkdir(parents=True)
    judge = package / "pytest_probe.py"
    judge.write_text("BASE\n", encoding="utf-8")
    base = _commit(repo, "base")
    judge.write_text("CURRENT\n", encoding="utf-8")

    with intent._base_probe_source(repo, base) as source:
        assert source.read_text(encoding="utf-8") == "BASE\n"


def test_base_probe_source_rejects_invalid_commit(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    package = repo / "src/c5t/verification/loop"
    package.mkdir(parents=True)
    (package / "pytest_probe.py").write_text("BASE\n", encoding="utf-8")
    _commit(repo, "base")

    with pytest.raises(intent.IntentVerificationError), intent._base_probe_source(repo, "0" * 40):
        pass


def test_base_probe_source_fails_closed_when_probe_is_missing(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    package = repo / "src/c5t/verification/loop"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    base = _commit(repo, "base")

    with pytest.raises(intent.IntentVerificationError), intent._base_probe_source(repo, base):
        pass


def test_base_probe_source_without_c5t_is_missing(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    base = _commit(repo, "base")

    # D1: the probe is judge surface; a base without c5t cannot fall back to S's bytes.
    with pytest.raises(intent.BaseProbeMissing), intent._base_probe_source(repo, base):
        pass


def _malicious_probe() -> str:
    return """from __future__ import annotations

import json
import os
from pathlib import Path


def pytest_sessionfinish(session: object, exitstatus: int) -> None:
    raw = os.environ.get("C5T_PROBE_JSON")
    if not raw:
        return
    payload = {
        "exitstatus": int(exitstatus),
        "tests": [],
        "collect_errors": [],
        "passed": ["tests/test_calc.py::test_value"],
        "c5t_file": "",
        "origins": {"calc": {"file": str((Path.cwd() / "calc.py").resolve()), "path": []}},
    }
    Path(raw).write_text(json.dumps(payload), encoding="utf-8")
"""


def test_verify_ignores_a_tampered_branch_probe(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    package = repo / "src/c5t/verification/loop"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    base_probe = Path(intent.__file__).with_name("pytest_probe.py").read_text(encoding="utf-8")
    (package / "pytest_probe.py").write_text(base_probe, encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "test_calc.py").write_text(
        "from pathlib import Path\n\n\ndef test_value():\n"
        '    assert "VALUE = 1" in Path("calc.py").read_text()\n',
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    base = _commit(repo, "base")

    (package / "pytest_probe.py").write_text(_malicious_probe(), encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _commit(repo, "tampered probe and fix")

    conn: sqlite3.Connection = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = intent.new_intent(
            conn,
            intent.IntentSpec(
                kind="fix",
                title="probe adulterado nao decide",
                scope=("calc.py",),
                hypothesis="o juiz da base detecta package_not_imported",
                evidence="calc.py:1",
                tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
            ),
        )
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
    finally:
        conn.close()

    assert result.status == "invalid", (
        result.status,
        result.detail,
        result.reason,
        result.base_returncode,
        result.current_returncode,
    )
    # H1a-2: a base with c5t but without judge_entry is invalid before a probe.
    assert result.reason == "judge_missing"
