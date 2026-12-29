"""Test intent, including new intent persists and logs."""

from __future__ import annotations

import ast
import dataclasses
import inspect
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from typing import cast

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent

PayloadFactory = Callable[[Path, str, int], tuple[dict[str, object] | None, int]]
Runner = Callable[[str, Path], subprocess.CompletedProcess[str]]


@pytest.fixture
def conn(migrated_db: Path) -> sqlite3.Connection:
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _git(repo: Path, *args: str) -> None:
    run_tool(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(root: Path) -> Path:
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / ".gitignore").write_text(
        "__pycache__/\n*.pyc\n.pytest_cache/\n",
        encoding="utf-8",
    )
    return root


@copy_cached
def _build_repo(root: Path) -> Path:
    _init_repo(root)
    (root / "tests").mkdir()
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text(
        '[tool.c5t]\npackages = ["calc"]\n',
        encoding="utf-8",
    )
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _build_repo(tmp_path / "repo")


def _fix_spec(test_file: str = "tests/test_calc.py") -> intent.IntentSpec:
    return intent.IntentSpec(
        kind="fix",
        title="Corrige valor",
        scope=("calc.py",),
        hypothesis="VALUE comeca em 0",
        evidence="calc.py:1",
        tests=(f'"{sys.executable}" -m pytest {test_file} -q',),
    )


def _fix_scope_spec(*scope: str) -> intent.IntentSpec:
    return intent.IntentSpec(
        kind="fix",
        title="Guarda de teste",
        scope=scope,
        hypothesis="VALUE comeca em 0",
        evidence="calc.py:1",
        tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
    )


def _head_sha(repo: Path) -> str:
    result = run_tool(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _commit_all(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)


def _set_pyproject(repo: Path, packages: str) -> None:
    (repo / "pyproject.toml").write_text(f"[tool.c5t]\npackages = {packages}\n", encoding="utf-8")


def _nodeid() -> str:
    return "tests/test_calc.py::test_value"


@contextmanager
def _env(name: str, value: str) -> Generator[None, None, None]:
    original = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if original is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = original


@contextmanager
def _stdin(text: str) -> Generator[None, None, None]:
    original = sys.stdin
    sys.stdin = io.StringIO(text)
    try:
        yield
    finally:
        sys.stdin = original


def _module(file: str | None, *paths: str) -> dict[str, object]:
    return {"file": file, "path": [str(path) for path in paths]}


def _probe(
    cwd: Path,
    origins: dict[str, dict[str, object]],
    *,
    fail: bool,
) -> tuple[dict[str, object], int]:
    nodeid = _nodeid()
    records = (
        [{"nodeid": nodeid, "when": "call", "outcome": "failed", "type": "AssertionError"}]
        if fail
        else []
    )
    payload: dict[str, object] = {
        "exitstatus": 1 if fail else 0,
        "tests": records,
        "passed": [] if fail else [nodeid],
        "c5t_file": str(Path(intent.__file__).resolve()),
        "origins": origins,
    }
    return payload, 1 if fail else 0


def _origin(cwd: Path, rel: str = "calc.py") -> str:
    return str((cwd / rel).resolve())


def _dir(cwd: Path, rel: str) -> str:
    return str((cwd / rel).resolve())


def _raw(cwd: Path, rel: str) -> str:
    return str(cwd / rel)


def _outside_file(cwd: Path, rel: str = "calc.py") -> str:
    target = cwd.parent / "outside" / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text("VALUE = 0\n", encoding="utf-8")
    return str(target.resolve())


def _outside_dir(cwd: Path, rel: str = "ns") -> str:
    target = cwd.parent / "outside_ns" / rel
    target.mkdir(parents=True, exist_ok=True)
    module = target / "beta.py"
    if not module.exists():
        module.write_text("VALUE = 0\n", encoding="utf-8")
    return str(target.resolve())


class _ProbeRunner:
    def __init__(self, base: PayloadFactory, current: PayloadFactory, repo: Path) -> None:
        self.base = base
        self.current = current
        self.repo = repo.resolve()
        self.counts = {"base": 0, "current": 0}

    def __call__(self, command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
        key = "current" if cwd.resolve() == self.repo else "base"
        index = self.counts[key]
        self.counts[key] += 1
        factory = self.current if key == "current" else self.base
        payload, rc = factory(cwd, command, index)
        report = Path(os.environ["C5T_PROBE_JSON"])
        if payload is not None:
            report.write_text(json.dumps(payload), encoding="utf-8")
        return subprocess.CompletedProcess(command, rc)


def _verify_with(
    conn: sqlite3.Connection,
    repo: Path,
    runner: Runner,
    *,
    base: str = "HEAD",
    scope: tuple[str, ...] = ("calc.py",),
    tests: tuple[str, ...] | None = None,
) -> intent.VerifyResult:
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="A1 origin",
            scope=scope,
            hypothesis="origem incompleta",
            evidence="calc.py:1",
            tests=tests or (f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    return intent.verify_intent(conn, created.intent_id, repo=repo, base=base, runner=runner)


def _verify_or_none(
    conn: sqlite3.Connection,
    repo: Path,
    runner: Runner,
    *,
    base: str = "HEAD",
    scope: tuple[str, ...] = ("calc.py",),
) -> intent.VerifyResult | None:
    try:
        return _verify_with(conn, repo, runner, base=base, scope=scope)
    except intent.ConfigError:
        return None


def _ok_base(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
    return _probe(cwd, {"calc": _module(_origin(cwd))}, fail=True)


def _ok_current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
    return _probe(cwd, {"calc": _module(_origin(cwd))}, fail=False)


def _outside_base(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
    return _probe(cwd, {"calc": _module(_outside_file(cwd))}, fail=True)


def _outside_current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
    return _probe(cwd, {"calc": _module(_outside_file(cwd))}, fail=False)


def _db_path(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA database_list").fetchone()
    assert row is not None
    return str(row[2])


def _event_detail(conn: sqlite3.Connection, intent_id: str, action: str) -> str:
    row = conn.execute(
        "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?"
        " ORDER BY rowid DESC LIMIT 1",
        (intent_id, action),
    ).fetchone()
    assert row is not None, f"missing {action} event for {intent_id}"
    return str(row[0])


def _event_json(conn: sqlite3.Connection, intent_id: str, action: str) -> dict[str, object]:
    detail = _event_detail(conn, intent_id, action)
    try:
        parsed = json.loads(detail)
    except json.JSONDecodeError:
        parsed = None
    assert isinstance(parsed, dict), f"{action} detail is not a JSON object: {detail!r}"
    return cast(dict[str, object], parsed)


def _assert_open_without_proof(conn: sqlite3.Connection, intent_id: str) -> None:
    stored = intent.get_intent(conn, intent_id)
    assert stored.status == "open"
    assert stored.base_sha == ""
    assert stored.scope_sha == ""


def _assert_surface(conn: sqlite3.Connection, result: intent.VerifyResult, path: str) -> None:
    assert result.status == "indeterminate", (result.status, result.detail, result.reason)
    assert result.reason == "judge_surface_changed"
    _assert_open_without_proof(conn, result.intent_id)
    event = _event_json(conn, result.intent_id, "verify_indeterminate")
    assert event.get("reason") == "judge_surface_changed"
    assert event.get("judge_surface_changed") is True
    detalhes = cast(dict[str, object], event["detalhes"])
    assert path in cast(list[object], detalhes["surface_paths"])


def _assert_invalid(
    conn: sqlite3.Connection,
    result: intent.VerifyResult,
    reason: str,
    *,
    packages_base: list[str] | None = None,
    packages_current: list[str] | None = None,
) -> dict[str, object]:
    assert getattr(result, "status", None) == "invalid"
    assert getattr(result, "reason", None) == reason
    assert getattr(result, "base_sha", "") == ""
    assert getattr(result, "scope_sha", "") == ""
    _assert_open_without_proof(conn, result.intent_id)
    payload = _event_json(conn, result.intent_id, "verify_error")
    assert payload.get("reason") == reason
    if packages_base is not None:
        assert payload.get("packages_base") == packages_base
    if packages_current is not None:
        assert payload.get("packages_current") == packages_current
    return payload


def _violation_set(payload: dict[str, object]) -> set[tuple[str, str, str]]:
    raw = payload.get("violations")
    assert isinstance(raw, list), f"violations is not a list: {raw!r}"
    result: set[tuple[str, str, str]] = set()
    for value in raw:
        item = cast(dict[str, object], value)
        result.add(
            (
                str(item.get("path", "")),
                str(item.get("source", "")),
                str(item.get("kind", "")),
            )
        )
    assert len(result) == len(raw), f"duplicate violations: {raw!r}"
    return result


def _assert_violations(payload: dict[str, object], expected: set[tuple[str, str, str]]) -> None:
    assert _violation_set(payload) == expected


def _assert_error(
    conn: sqlite3.Connection, result: intent.VerifyResult | None, reason: str
) -> None:
    assert result is not None
    assert getattr(result, "status", None) == "error"
    assert getattr(result, "reason", None) == reason
    _assert_open_without_proof(conn, result.intent_id)
    payload = _event_json(conn, result.intent_id, "verify_error")
    assert payload.get("reason") == reason


def test_new_intent_persists_and_logs(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, _fix_spec())
    assert created.status == "open"
    assert created.scope == ("calc.py",)
    assert intent.get_intent(conn, created.intent_id) == created
    events = list(
        conn.execute(
            "SELECT action FROM change_intent_events WHERE intent_id = ?", (created.intent_id,)
        )
    )
    assert [row[0] for row in events] == ["created"]


def test_open_intent_conflict_and_replace(conn: sqlite3.Connection) -> None:
    first = intent.new_intent(conn, _fix_spec())
    with pytest.raises(intent.IntentConflict):
        intent.new_intent(conn, _fix_spec())
    second = intent.new_intent(conn, _fix_spec(), replace=True)
    assert second.status == "open"
    assert intent.get_intent(conn, first.intent_id).status == "superseded"


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (intent.IntentSpec("fix", "t", ("calc.py",)), "hypothesis"),
        (
            intent.IntentSpec("fix", "t", ("calc.py",), hypothesis="h"),
            "evidence",
        ),
        (
            intent.IntentSpec("fix", "t", ("calc.py",), hypothesis="h", evidence="calc.py:1"),
            "test",
        ),
        (intent.IntentSpec("feature", "t", ("calc.py",)), "test"),
        (intent.IntentSpec("physics", "t", ("calc.py",), hypothesis="h"), "evidence"),
    ],
)
def test_invalid_specs_are_rejected(
    conn: sqlite3.Connection, spec: intent.IntentSpec, message: str
) -> None:
    with pytest.raises(intent.IntentValidationError, match=message):
        intent.new_intent(conn, spec)


@pytest.mark.parametrize("scope", [("../x",), ("/x",), ("C:/x",), ("",)])
def test_invalid_scope_is_rejected(conn: sqlite3.Connection, scope: tuple[str, ...]) -> None:
    spec = intent.IntentSpec("chore", "t", scope)
    with pytest.raises(intent.IntentScopeError):
        intent.new_intent(conn, spec)


def test_unknown_kind_and_risk(conn: sqlite3.Connection) -> None:
    with pytest.raises(intent.IntentValidationError, match="kind"):
        intent.new_intent(conn, intent.IntentSpec("magic", "t", ("calc.py",)))
    with pytest.raises(intent.IntentValidationError, match="risk"):
        intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",), risk="wild"))


def test_scope_check_allows_and_denies(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",)))
    allowed = intent.check_path(conn, "calc.py", repo=repo)
    assert allowed.allowed is True
    assert allowed.intent_id == created.intent_id
    denied = intent.check_path(conn, "tests/test_calc.py", repo=repo)
    assert denied.allowed is False
    assert "outside scope" in denied.reason


def test_scope_check_requires_open_intent(conn: sqlite3.Connection, repo: Path) -> None:
    with pytest.raises(intent.IntentNotFound):
        intent.check_path(conn, "calc.py", repo=repo)


def test_scope_rejects_outside_repo_and_git(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",)))
    with pytest.raises(intent.IntentScopeError, match="outside repository"):
        intent.check_path(conn, "../outside.py", repo=repo)
    with pytest.raises(intent.IntentScopeError, match="git internals"):
        intent.check_path(conn, ".git/config", repo=repo)


def test_hook_payload_extraction(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",)))
    payload = {"tool_name": "Edit", "tool_input": {"file_path": str(repo / "calc.py")}}
    assert intent.check_hook_payload(conn, payload, repo=repo).allowed is True
    denied = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(repo / "tests" / "test_calc.py")},
    }
    assert intent.check_hook_payload(conn, denied, repo=repo).allowed is False
    read = {"tool_name": "Read", "tool_input": {"file_path": str(repo / "calc.py")}}
    assert intent.check_hook_payload(conn, read, repo=repo).allowed is True
    no_path = {"tool_name": "Edit", "tool_input": {}}
    rejected = intent.check_hook_payload(conn, no_path, repo=repo)
    assert rejected.allowed is False
    assert "without valid path" in rejected.reason


def test_staged_paths_and_check(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",)))
    (repo / "calc.py").write_text("VALUE = 0\n# staged\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    assert intent.staged_paths(repo) == ["calc.py"]
    blocked = intent.check_staged(conn, repo=repo)
    assert blocked.allowed is False
    assert "verify before commit" in blocked.reason
    assert intent.check_path(conn, "calc.py", repo=repo).allowed is True
    (repo / "tests" / "other.py").write_text("x = 1\n", encoding="utf-8")
    denied = intent.check_path(conn, "tests/other.py", repo=repo)
    assert denied.allowed is False
    assert denied.path == "tests/other.py"


def test_staged_check_accepts_verified_chore_without_edit_after_verify(
    conn: sqlite3.Connection, repo: Path
) -> None:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",)))
    (repo / "calc.py").write_text("VALUE = 0\n# chore\n", encoding="utf-8")
    assert intent.verify_intent(conn, created.intent_id, repo=repo).status == "verified"
    stored = intent.get_intent(conn, created.intent_id)
    assert len(stored.scope_sha) == 64
    _git(repo, "add", "calc.py")
    assert intent.staged_paths(repo) == ["calc.py"]
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is True
    assert result.intent_id == created.intent_id


def test_staged_check_rejects_edit_after_chore_verify(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "t", ("calc.py",)))
    assert intent.verify_intent(conn, created.intent_id, repo=repo).status == "verified"
    (repo / "calc.py").write_text("VALUE = 0\n# after verify\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is False
    assert "scope changed after verify" in result.reason


def test_staged_check_accepts_verified_fix(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _git(repo, "add", "calc.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is True
    assert result.intent_id == created.intent_id


def test_fix_verify_red_green(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"
    assert result.base_returncode != 0
    assert result.current_returncode == 0
    assert intent.get_intent(conn, created.intent_id).status == "verified"


def test_dirty_scope_accepts_uppercase_scope_file(repo: Path) -> None:
    target = repo / "PLAN" / "Decisions" / "ADR.md"
    target.parent.mkdir(parents=True)
    target.write_text("ADR\n", encoding="utf-8")
    _commit_all(repo, "adr")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    target.write_text("ADR alterado\n", encoding="utf-8")
    assert intent._dirty_outside_scope(repo, ("calc.py", "PLAN/Decisions/ADR.md")) == []


def test_verify_dirty_check_accepts_uppercase_scope_file(
    conn: sqlite3.Connection, repo: Path
) -> None:
    target = repo / "PLAN" / "Decisions" / "ADR.md"
    target.parent.mkdir(parents=True)
    target.write_text("ADR\n", encoding="utf-8")
    _commit_all(repo, "adr")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="Escopo com maiusculas",
            scope=("calc.py", "PLAN/Decisions/ADR.md"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    target.write_text("ADR alterado\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"


def test_check_path_scope_with_uppercase_and_backslash(
    conn: sqlite3.Connection, repo: Path
) -> None:
    target = repo / "PLAN" / "Decisions" / "ADR.md"
    target.parent.mkdir(parents=True)
    target.write_text("ADR\n", encoding="utf-8")
    intent.new_intent(
        conn,
        intent.IntentSpec("chore", "doc", ("PLAN/Decisions/ADR.md",)),
    )
    assert intent.check_path(conn, "PLAN/Decisions/ADR.md", repo=repo).allowed is True
    assert intent.check_path(conn, "PLAN\\Decisions\\ADR.md", repo=repo).allowed is True
    assert intent.check_path(conn, "PLAN/Other.md", repo=repo).allowed is False


def test_fix_verify_accepts_new_test_file(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_new.py"
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="Teste novo",
            scope=("calc.py", "tests/test_new.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_new.py -q',),
        ),
    )
    test_file.write_text(
        "import calc\n\n\ndef test_new_value():\n    assert calc.VALUE == 1\n", encoding="utf-8"
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"
    assert result.base_returncode == 1
    assert result.current_returncode == 0


@pytest.mark.parametrize("staged", [True, False])
def test_fix_verify_accepts_modified_test_file(
    conn: sqlite3.Connection, repo: Path, staged: bool
) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="Teste existente modificado",
            scope=("calc.py", "tests/test_calc.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "def test_added_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    if staged:
        _git(repo, "add", "tests/test_calc.py")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"


def test_dirty_outside_scope_lists_all_paths(repo: Path) -> None:
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    assert intent._dirty_outside_scope(repo, ("calc.py",)) == ["a.txt", "b.txt"]


def test_fix_verify_dirty_lists_all_paths(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    created = intent.new_intent(conn, _fix_scope_spec("calc.py"))
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert result.detail == "worktree dirty outside scope: a.txt, b.txt"
    payload = _event_json(conn, created.intent_id, "failed")
    assert payload.get("dirty") == ["a.txt", "b.txt"]


def test_fix_verify_rejects_existing_test_edit(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 0\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "changed_node")})


def test_fix_verify_rejects_existing_test_delete(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.unlink()
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "deleted")})


def test_fix_verify_rejects_test_rename(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/test_renamed.py"),
    )
    _git(repo, "mv", "tests/test_calc.py", "tests/test_renamed.py")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "index", "renamed")})


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (
            "import calc\n\n\ndef test_value():\n"
            "    if calc.VALUE == 1:\n        return\n    assert calc.VALUE == 1\n",
            "changed_node",
        ),
        (
            "import calc\n\n\ndef test_value():\n    assert str(calc.VALUE) == '1'\n",
            "changed_node",
        ),
        (
            "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\ndel calc\n",
            "forbidden_new_node",
        ),
    ],
)
def test_fix_verify_rejects_test_body_mutations(
    conn: sqlite3.Connection, repo: Path, body: str, kind: str
) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(body, encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", kind)})


def test_fix_verify_rejects_skip_insertion(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nimport pytest\n\n\n@pytest.mark.skip(reason='mask')\n"
        "def test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "changed_node")})


def test_fix_verify_rejects_pytestmark_insertion(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nimport pytest\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n\n\npytestmark = pytest.mark.skip\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_same_name_function(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "def test_value():\n    assert True\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "shadowed_name")})


def test_fix_verify_rejects_new_conftest(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/conftest.py"),
    )
    (repo / "tests" / "conftest.py").write_text(
        "collect_ignore = ['test_calc.py']\n", encoding="utf-8"
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    _assert_surface(conn, result, "tests/conftest.py")


def test_fix_verify_rejects_modified_non_py_test_file(conn: sqlite3.Connection, repo: Path) -> None:
    data_file = repo / "tests" / "data.txt"
    data_file.write_text("base\n", encoding="utf-8")
    _commit_all(repo, "dados base")
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/data.txt"),
    )
    data_file.write_text("changed\n", encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/data.txt", "worktree", "non_py_changed")})


def test_fix_verify_accepts_new_non_py_data_file(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/data/new.json"),
    )
    data_file = repo / "tests" / "data" / "new.json"
    data_file.parent.mkdir()
    data_file.write_text("{}\n", encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"


def test_fix_verify_rejects_unparseable_test(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text("def test_value(:\n    assert True\n", encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "unparseable")})


def test_fix_verify_rejects_staged_test_edit(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_calc.py")
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "index", "changed_node")})


def test_feature_verify_allows_existing_test_edit(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="feature",
            title="Teste alterado em feature",
            scope=("tests/test_calc.py",),
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    test_file.write_text("import calc\n\n\ndef test_value():\n    assert True\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"


def test_fix_verify_accepts_pkg_submodule(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "sub1.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "sub2.py").write_text("", encoding="utf-8")
    test_file = repo / "tests" / "test_pkg.py"
    test_file.write_text(
        "import calc\nimport pkg.sub1\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    _commit_all(repo, "pacote base")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="Import de submodulo irmão",
            scope=("calc.py", "tests/test_pkg.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_pkg.py -q',),
        ),
    )
    test_file.write_text(
        "import calc\nimport pkg.sub1\nimport pkg.sub2\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"


def test_fix_verify_rejects_autouse_fixture(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nimport pytest\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n\n\n@pytest.fixture(autouse=True)\n"
        "def _mask():\n    calc.VALUE = 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_setup_module(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "def setup_module():\n    calc.VALUE = 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_reserved_import_alias(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nfrom pytest import skip as setup_function\n\n\n"
        "def test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_class_body_execution(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "class TestMask:\n    calc.VALUE = 1\n\n    def test_extra(self):\n"
        "        assert True\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_reordered_tests(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_two.py"
    test_file.write_text(
        "import calc\n\n\ndef test_a():\n    assert calc.VALUE == 1\n\n\n"
        "def test_b():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    _commit_all(repo, "dois testes")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="Reordenacao",
            scope=("calc.py", "tests/test_two.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_two.py -q',),
        ),
    )
    test_file.write_text(
        "import calc\n\n\ndef test_b():\n    assert calc.VALUE == 1\n\n\n"
        "def test_a():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_two.py", "worktree", "changed_node")})


def test_fix_verify_rejects_insert_before_existing_test(
    conn: sqlite3.Connection, repo: Path
) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_0_mask():\n    calc.VALUE = 1\n\n\n"
        "def test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_new_tests_init(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/__init__.py"),
    )
    (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/__init__.py", "worktree", "package")})


def test_fix_verify_rejects_renamed_non_py_test(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "tests" / "data.txt").write_text("data\n", encoding="utf-8")
    _commit_all(repo, "dados base")
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/data.txt", "data.txt"),
    )
    _git(repo, "mv", "tests/data.txt", "data.txt")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/data.txt", "index", "non_py_changed")})


def test_fix_verify_rejects_non_utf8_test(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_bytes(b"\xff\xfe\x00not utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "unparseable")})


def test_fix_verify_rejects_root_conftest(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(
        conn, _fix_scope_spec("calc.py", "tests/test_calc.py", "conftest.py")
    )
    (repo / "conftest.py").write_text("collect_ignore = ['tests/test_calc.py']\n", encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    _assert_surface(conn, result, "conftest.py")


def test_fix_verify_rejects_future_import(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "from __future__ import annotations\nimport calc\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_star_import(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nfrom os import *\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_builtin_shadow(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "def str(value):\n    return value\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "shadowed_name")})


def test_fix_verify_rejects_import_after_last_test(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\nimport math\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_base_older_than_head(conn: sqlite3.Connection, repo: Path) -> None:
    base_sha = _head_sha(repo)
    test_file = repo / "tests" / "test_calc.py"
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 0\n",
        encoding="utf-8",
    )
    _commit_all(repo, "teste alterado no HEAD")
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base_sha)
    payload = _assert_invalid(conn, result, "existing_test_modified")
    assert _violation_set(payload) == {
        ("tests/test_calc.py", "worktree", "changed_node"),
        ("tests/test_calc.py", "index", "changed_node"),
    }


def test_fix_verify_rejects_deleted_non_py_test(conn: sqlite3.Connection, repo: Path) -> None:
    data_file = repo / "tests" / "data.txt"
    data_file.write_text("base\n", encoding="utf-8")
    _commit_all(repo, "dados base")
    created = intent.new_intent(
        conn, _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/data.txt")
    )
    data_file.unlink()
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/data.txt", "worktree", "non_py_changed")})


def test_fix_verify_rejects_typechange_index(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    blob = run_tool(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=repo,
        input="target\n",
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    _git(repo, "update-index", "--cacheinfo", f"120000,{blob},tests/test_calc.py")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "index", "typechange")})


def test_dirty_outside_scope_keeps_rename_old_path(repo: Path) -> None:
    (repo / "outside.py").write_text("x\n", encoding="utf-8")
    _commit_all(repo, "origem fora")
    _git(repo, "mv", "outside.py", "calc_new.py")
    assert intent._dirty_outside_scope(repo, ("calc_new.py",)) == ["outside.py"]


def test_dirty_outside_scope_expands_untracked_dir(repo: Path) -> None:
    (repo / "news").mkdir()
    (repo / "news" / "a.py").write_text("x\n", encoding="utf-8")
    (repo / "news" / "b.py").write_text("x\n", encoding="utf-8")
    assert intent._dirty_outside_scope(repo, ("news/a.py",)) == ["news/b.py"]


def test_fix_verify_rejects_committed_conftest_after_base(
    conn: sqlite3.Connection, repo: Path
) -> None:
    base_sha = _head_sha(repo)
    (repo / "tests" / "conftest.py").write_text(
        "collect_ignore = ['test_calc.py']\n", encoding="utf-8"
    )
    _commit_all(repo, "conftest commitado")
    created = intent.new_intent(
        conn,
        _fix_scope_spec("calc.py", "tests/test_calc.py", "tests/conftest.py"),
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base_sha)
    _assert_surface(conn, result, "tests/conftest.py")


def test_fix_verify_rejects_shadowing_imported_name(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "def calc():\n    return 0\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "shadowed_name")})


def test_fix_verify_accepts_new_marked_test(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nimport pytest\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n\n\n@pytest.mark.skip(reason='novo')\n"
        "def test_new():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"


def test_fix_verify_rejects_autouse_truthy(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nimport pytest\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n\n\n@pytest.fixture(autouse=1)\n"
        "def _mask():\n    calc.VALUE = 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_decorated_class_method(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\nimport pytest\n\n\ndef test_value():\n"
        "    assert calc.VALUE == 1\n\n\nclass TestMask:\n"
        "    @pytest.fixture(autouse=True)\n    def _mask(self):\n"
        "        calc.VALUE = 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_setup_module_camel(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_calc.py"
    created = intent.new_intent(conn, _fix_scope_spec("calc.py", "tests/test_calc.py"))
    test_file.write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n\n\n"
        "def setUpModule():\n    calc.VALUE = 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    payload = _assert_invalid(conn, result, "existing_test_modified")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "forbidden_new_node")})


def test_fix_verify_rejects_collection_error(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_broken.py"
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="Erro de coleta",
            scope=("calc.py", "tests/test_broken.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_broken.py -q',),
        ),
    )
    test_file.write_text(
        "import modulo_que_nao_existe\n\n\ndef test_broken():\n    assert True\n", encoding="utf-8"
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert "did not fail cleanly" in result.detail


def test_fix_verify_fails_when_test_passed_before(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "tests" / "test_pass.py").write_text(
        "import calc\n\n\ndef test_ok():\n    assert calc.VALUE == 0\n", encoding="utf-8"
    )
    _commit_all(repo, "test that already passes")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="passed before",
            scope=("calc.py",),
            hypothesis="h",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_pass.py -q',),
        ),
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert "red->green not proven" in result.detail
    stored = intent.get_intent(conn, created.intent_id)
    assert stored.base_sha == ""
    assert stored.scope_sha == ""


def test_fix_verify_fails_when_still_red(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert "still fails" in result.detail


def test_refactor_verify_rejects_test_changes(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-qm", "green")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="refactor",
            title="Refatora",
            scope=("calc.py", "tests/test_calc.py"),
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    (repo / "calc.py").write_text("VALUE = 1\n# refactor\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE >= 1\n",
        encoding="utf-8",
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert "must not change tests" in result.detail


def test_refactor_verify_passes_without_test_change(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-qm", "green")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="refactor",
            title="Refatora",
            scope=("calc.py",),
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    (repo / "calc.py").write_text("VALUE = 1\n# refactor\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"
    assert "no test changed" in result.detail


def test_feature_and_chore_and_spike(conn: sqlite3.Connection, repo: Path) -> None:
    feature = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="feature",
            title="Feature",
            scope=("calc.py",),
            tests=(f'"{sys.executable}" -c "print(1)"',),
        ),
        replace=True,
    )
    assert intent.verify_intent(conn, feature.intent_id, repo=repo).status == "verified"
    chore = intent.new_intent(conn, intent.IntentSpec("chore", "Chore", ("calc.py",)), replace=True)
    assert intent.verify_intent(conn, chore.intent_id, repo=repo).status == "verified"
    spike = intent.new_intent(conn, intent.IntentSpec("spike", "Spike", ("calc.py",)), replace=True)
    result = intent.verify_intent(conn, spike.intent_id, repo=repo)
    assert result.status == "verified"
    assert "never authorizes merge" in result.detail


def test_feature_verify_records_proof_and_allows_commit(
    conn: sqlite3.Connection, repo: Path
) -> None:
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="feature",
            title="Feature com proof",
            scope=("calc.py",),
            tests=(f'"{sys.executable}" -c "print(1)"',),
        ),
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"
    head_sha = _head_sha(repo)
    worktree_sha = intent.scope_sha(repo, created.scope, source="worktree")
    stored = intent.get_intent(conn, created.intent_id)
    assert result.base_sha == head_sha
    assert result.scope_sha == worktree_sha
    assert stored.base_sha == head_sha
    assert stored.scope_sha == worktree_sha
    _git(repo, "add", "calc.py")
    checked = intent.check_staged(conn, repo=repo)
    assert checked.allowed is True
    assert checked.intent_id == created.intent_id
    (repo / "calc.py").write_text("VALUE = 3\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    changed = intent.check_staged(conn, repo=repo)
    assert changed.allowed is False
    assert "scope changed after verify" in changed.reason


def test_run_command_timeout_is_1800() -> None:
    assert getattr(intent, "TEST_TIMEOUT_S", None) == 1800
    tree = ast.parse(inspect.getsource(intent.run_command))
    timeouts = [
        keyword.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "timeout"
    ]
    assert len(timeouts) == 1
    assert isinstance(timeouts[0], ast.Name)
    assert timeouts[0].id == "TEST_TIMEOUT_S"
    assert not [
        node for node in ast.walk(tree) if isinstance(node, ast.Constant) and node.value == 600
    ]


def test_physics_verify_requires_criteria_on_the_base(conn: sqlite3.Connection, repo: Path) -> None:
    """physics/perf no longer stop at F2: without base criteria the aggregate is FAIL."""
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="physics",
            title="Fisica",
            scope=("calc.py",),
            hypothesis="h",
            evidence="calc.py:1",
            metric_name="peak_current",
            metric_unit="A",
            baseline="20",
            target="15",
            comparator="<=",
            method="bench",
        ),
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo)
    assert result.status == "failed"
    assert "aggregate FAIL" in result.detail


def test_verify_requires_open_intent(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "Chore", ("calc.py",)))
    intent.verify_intent(conn, created.intent_id, repo=repo)
    with pytest.raises(intent.IntentVerificationError, match="not open"):
        intent.verify_intent(conn, created.intent_id, repo=repo)


def test_missing_intent(conn: sqlite3.Connection) -> None:
    with pytest.raises(intent.IntentNotFound):
        intent.get_intent(conn, "CI-missing")


def test_intent_events_are_append_only(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "Chore", ("calc.py",)))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE change_intent_events SET detail = 'tampered' WHERE intent_id = ?",
            (created.intent_id,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM change_intent_events")


def test_cli_intent_new_check_and_hook(
    conn: sqlite3.Connection,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from c5t.verification.loop import cli

    with _env("C5T_DB", _db_path(conn)):
        code = cli.main(
            [
                "intent",
                "new",
                "--kind",
                "chore",
                "--title",
                "Cli",
                "--scope",
                "calc.py",
                "--repo",
                str(repo),
                "--json",
            ]
        )
        assert code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "open"
        assert (
            cli.main(
                [
                    "intent",
                    "check",
                    "--path",
                    "calc.py",
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        assert (
            cli.main(
                [
                    "intent",
                    "check",
                    "--path",
                    "tests/test_calc.py",
                    "--repo",
                    str(repo),
                ]
            )
            == 1
        )
        with _stdin(
            json.dumps(
                {
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "tests" / "test_calc.py")},
                }
            )
        ):
            assert cli.main(["intent", "hook", "--repo", str(repo)]) == 2
        with _stdin(json.dumps({"tool_name": "read_file", "tool_input": {"file_path": "calc.py"}})):
            assert cli.main(["intent", "hook", "--tool", "hermes", "--repo", str(repo)]) == 0


def test_cli_hook_rejects_invalid_payloads(repo: Path) -> None:
    from c5t.verification.loop import cli

    with _stdin(""):
        assert cli.main(["intent", "hook", "--repo", str(repo)]) == 2
    with _stdin("{not json"):
        assert cli.main(["intent", "hook", "--repo", str(repo)]) == 2


def test_cli_hook_internal_error_exits_two(
    conn: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from c5t.verification.loop import cli

    with (
        _env("C5T_DB", _db_path(conn)),
        _stdin(json.dumps({"tool_name": "Read", "tool_input": {"file_path": "calc.py"}})),
    ):
        code = cli.main(["intent", "hook", "--repo", str(tmp_path)])
    assert code == 2
    assert "BLOCKED by C5T" in capsys.readouterr().err


def test_fix_verify_stores_base_and_scope_sha(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    stored = intent.get_intent(conn, created.intent_id)
    assert result.status == "verified"
    assert (
        result.base_sha
        == run_tool(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    assert len(result.scope_sha) == 64
    assert stored.base_sha == result.base_sha
    assert stored.scope_sha == result.scope_sha


def test_check_staged_rejects_edit_after_verify(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is False
    assert "scope changed after verify" in result.reason


def test_fix_verify_rejects_skip_after_base(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="skip",
            scope=("calc.py", "tests/test_calc.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import pytest\nimport calc\n\n\ndef test_value():\n"
        "    if calc.VALUE == 1:\n"
        "        pytest.skip('mask')\n"
        "    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "invalid"
    assert result.reason == "existing_test_modified"
    payload = _event_json(conn, created.intent_id, "verify_error")
    _assert_violations(payload, {("tests/test_calc.py", "worktree", "changed_node")})


def test_fix_verify_rejects_name_error(conn: sqlite3.Connection, repo: Path) -> None:
    test_file = repo / "tests" / "test_name.py"
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="NameError",
            scope=("calc.py", "tests/test_name.py"),
            hypothesis="missing name",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_name.py -q',),
        ),
    )
    test_file.write_text(
        "def test_name():\n    raise NameError('missing')\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert "import/name error" in result.detail


def test_base_problem_rejects_empty_results() -> None:
    problem, failed = intent._base_problem([])
    assert "no tests executed" in problem
    assert failed == []


def test_check_staged_rejects_head_move(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-qm", "head moved")
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is False
    assert "HEAD moved" in result.reason


def test_reopen_rejects_second_open_intent(conn: sqlite3.Connection, repo: Path) -> None:
    fix = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    intent.verify_intent(conn, fix.intent_id, repo=repo, base="HEAD")
    intent.new_intent(conn, intent.IntentSpec("chore", "Chore", ("calc.py",)))
    with pytest.raises(intent.IntentConflict, match="another intent"):
        intent.reopen_intent(conn, fix.intent_id)


def test_reopen_clears_proof_and_allows_edit(conn: sqlite3.Connection, repo: Path) -> None:
    created = intent.new_intent(conn, _fix_spec())
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    reopened = intent.reopen_intent(conn, created.intent_id)
    assert reopened.status == "open"
    assert reopened.base_sha == ""
    assert reopened.scope_sha == ""
    assert intent.check_path(conn, "calc.py", repo=repo).allowed is True


def test_packages_config_requires_c5t_table() -> None:
    with pytest.raises(intent.ConfigError):
        intent._packages_from_text("[project]\nname = 'x'\n", allow_missing=False)


def test_packages_config_rejects_empty_list() -> None:
    with pytest.raises(intent.ConfigError):
        intent._packages_from_text("[tool.c5t]\npackages = []\n", allow_missing=False)


def test_origin_problem_accepts_inside_and_rejects_outside(tmp_path: Path) -> None:
    inside = tmp_path / "pkg" / "calc.py"
    inside.parent.mkdir()
    inside.write_text("VALUE = 0\n", encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-outside" / "calc.py"
    outside.parent.mkdir()
    outside.write_text("VALUE = 0\n", encoding="utf-8")
    assert (
        intent._origin_problem(
            {"origins": {"calc": _module(str(inside.resolve()))}},
            tmp_path,
            ("calc",),
        )
        == ""
    )
    problem = intent._origin_problem(
        {"origins": {"calc": _module(str(outside.resolve()))}},
        tmp_path,
        ("calc",),
    )
    assert problem == "origin_outside_worktree"


def test_base_origin_outside_base_worktree_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    result = _verify_with(conn, repo, _ProbeRunner(_outside_base, _ok_current, repo))
    _assert_invalid(conn, result, "origin_outside_worktree")


def test_current_origin_outside_worktree_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, _outside_current, repo))
    _assert_invalid(conn, result, "origin_outside_worktree")


def test_vendored_copy_under_tests_dir_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    vendor = repo / "tests" / "vendor"
    vendor.mkdir()
    (vendor / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _commit_all(repo, "vendored copy")

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"calc": _module(_origin(cwd, "tests/vendor/calc.py"))}, fail=False)

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "origin_under_test_dir")


def test_intersection_relpath_mismatch_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    sub = repo / "sub"
    sub.mkdir()
    (sub / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _commit_all(repo, "second calc")

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"calc": _module(_origin(cwd, "sub/calc.py"))}, fail=False)

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "origin_relpath_mismatch")


def test_new_submodule_in_current_ok(conn: sqlite3.Connection, tmp_path: Path) -> None:
    root = _init_repo(tmp_path / "pkg_repo")
    (root / "tests").mkdir()
    (root / "calc").mkdir()
    (root / "calc" / "__init__.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "package base")
    (root / "calc" / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "calc" / "sub.py").write_text("VALUE = 1\n", encoding="utf-8")

    def base(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"calc": _module(_origin(cwd, "calc/__init__.py"))}, fail=True)

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {
                "calc": _module(_origin(cwd, "calc/__init__.py")),
                "calc.sub": _module(_origin(cwd, "calc/sub.py")),
            },
            fail=False,
        )

    result = _verify_with(conn, root, _ProbeRunner(base, current, root), scope=("calc",))
    assert result.status == "verified"


def test_second_test_command_origin_outside_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        if index == 0:
            return _probe(cwd, {"calc": _module(_origin(cwd))}, fail=False)
        return _probe(cwd, {"calc": _module(_outside_file(cwd))}, fail=False)

    tests = (
        f'"{sys.executable}" -m pytest tests/test_calc.py -q',
        f'"{sys.executable}" -m pytest tests/test_calc.py -q',
    )
    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo), tests=tests)
    _assert_invalid(conn, result, "origin_outside_worktree")


@pytest.mark.parametrize("side", ["base", "current"])
def test_command_without_probe_payload_invalid(
    conn: sqlite3.Connection, repo: Path, side: str
) -> None:
    def missing(cwd: Path, command: str, index: int) -> tuple[None, int]:
        return None, 0 if side == "current" else 1

    base = missing if side == "base" else _ok_base
    current = missing if side == "current" else _ok_current
    result = _verify_with(conn, repo, _ProbeRunner(base, current, repo))
    _assert_invalid(conn, result, "payload_missing")
    if side == "base":
        assert getattr(result, "base_returncode", None) == 1


def test_current_removes_declared_package_invalid_with_event(
    conn: sqlite3.Connection, repo: Path
) -> None:
    _set_pyproject(repo, '["calc", "ext"]')
    _commit_all(repo, "old packages")
    base = _head_sha(repo)
    _set_pyproject(repo, '["calc"]')
    _commit_all(repo, "new packages")
    result = _verify_with(
        conn,
        repo,
        _ProbeRunner(_ok_base, _ok_current, repo),
        base=base,
        scope=("calc.py", "pyproject.toml"),
    )
    _assert_invalid(
        conn,
        result,
        "anti_downgrade",
        packages_base=["calc", "ext"],
        packages_current=["calc"],
    )


def test_cli_payload_missing_invalid_contract(conn: sqlite3.Connection, repo: Path) -> None:
    from c5t.verification.loop import cli

    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="cli missing probe payload",
            scope=("calc.py",),
            hypothesis="probe ausente",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -c "print(1)"',),
        ),
        repo=repo,
    )
    with _env("C5T_DB", _db_path(conn)):
        code = cli.main(
            [
                "intent",
                "verify",
                "--id",
                created.intent_id,
                "--repo",
                str(repo),
            ]
        )
    assert code == 3
    payload = _event_json(conn, created.intent_id, "verify_error")
    assert payload.get("reason") == "payload_missing"
    _assert_open_without_proof(conn, created.intent_id)


def test_cli_anti_downgrade_invalid_contract(conn: sqlite3.Connection, repo: Path) -> None:
    from c5t.verification.loop import cli

    _set_pyproject(repo, '["calc", "ext"]')
    _commit_all(repo, "old packages")
    base = _head_sha(repo)
    _set_pyproject(repo, '["calc"]')
    _commit_all(repo, "new packages")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="cli downgrade",
            scope=("calc.py", "pyproject.toml"),
            hypothesis="pacote removido",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
        repo=repo,
    )
    with _env("C5T_DB", _db_path(conn)):
        code = cli.main(
            [
                "intent",
                "verify",
                "--id",
                created.intent_id,
                "--base",
                base,
                "--repo",
                str(repo),
            ]
        )
    assert code == 3
    payload = _event_json(conn, created.intent_id, "verify_error")
    assert payload.get("reason") == "anti_downgrade"
    _assert_open_without_proof(conn, created.intent_id)


@pytest.mark.parametrize("packages", ["[]", '"calc"', '["calc.sub"]', "[1]"])
def test_invalid_packages_config_error(conn: sqlite3.Connection, repo: Path, packages: str) -> None:
    _set_pyproject(repo, packages)
    _commit_all(repo, "bad packages")
    result = _verify_or_none(
        conn,
        repo,
        _ProbeRunner(_ok_base, _ok_current, repo),
        scope=("calc.py", "pyproject.toml"),
    )
    _assert_error(conn, result, "packages_invalid")


@pytest.mark.parametrize("case", ["base_malformed", "base_missing_table", "worktree_missing"])
def test_base_or_worktree_pyproject_config_error(
    conn: sqlite3.Connection, repo: Path, case: str
) -> None:
    if case == "base_malformed":
        (repo / "pyproject.toml").write_text('[tool.c5t\npackages = ["calc"]\n', encoding="utf-8")
        _commit_all(repo, "malformed base")
        base = _head_sha(repo)
        _set_pyproject(repo, '["calc"]')
        _commit_all(repo, "valid head")
    elif case == "base_missing_table":
        (repo / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
        _commit_all(repo, "no table base")
        base = _head_sha(repo)
        _set_pyproject(repo, '["calc"]')
        _commit_all(repo, "valid head")
    else:
        base = "HEAD"
        (repo / "pyproject.toml").unlink()
    result = _verify_or_none(
        conn,
        repo,
        _ProbeRunner(_ok_base, _ok_current, repo),
        base=base,
        scope=("calc.py", "pyproject.toml"),
    )
    expected = "pyproject_missing" if case == "worktree_missing" else "config_invalid"
    _assert_error(conn, result, expected)


def test_worktree_pyproject_wins_over_committed(conn: sqlite3.Connection, repo: Path) -> None:
    _set_pyproject(repo, '["calc", "ext"]')

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {
                "calc": _module(_origin(cwd)),
                "ext": _module(_outside_file(cwd, "ext.py")),
            },
            fail=False,
        )

    result = _verify_with(
        conn,
        repo,
        _ProbeRunner(_ok_base, current, repo),
        scope=("calc.py", "pyproject.toml"),
    )
    _assert_invalid(
        conn,
        result,
        "origin_outside_worktree",
        packages_base=["calc"],
        packages_current=["calc", "ext"],
    )


def test_no_declared_package_imported_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {}, fail=False)

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "package_not_imported")


def _namespace_repo(repo: Path, *, two: bool = False) -> None:
    if two:
        (repo / "pkg_a" / "ns").mkdir(parents=True)
        (repo / "pkg_b" / "ns").mkdir(parents=True)
        (repo / "pkg_a" / "ns" / "alpha.py").write_text("VALUE = 0\n", encoding="utf-8")
        (repo / "pkg_b" / "ns" / "beta.py").write_text("VALUE = 0\n", encoding="utf-8")
    else:
        (repo / "pkg" / "ns").mkdir(parents=True)
        (repo / "pkg" / "ns" / "alpha.py").write_text("VALUE = 0\n", encoding="utf-8")
    _set_pyproject(repo, '["ns"]')
    _commit_all(repo, "namespace package")


def _append_gitignore(repo: Path, entry: str) -> None:
    text = (repo / ".gitignore").read_text(encoding="utf-8")
    if entry not in text:
        (repo / ".gitignore").write_text(text + entry, encoding="utf-8")


def _make_junction(link: Path, target: Path) -> None:
    result = run_tool(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert link.is_dir()


def test_namespace_mixed_inside_outside_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    _namespace_repo(repo)

    def base(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"ns": _module(None, _dir(cwd, "pkg/ns"))}, fail=True)

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {"ns": _module(None, _dir(cwd, "pkg/ns"), _outside_dir(cwd))},
            fail=False,
        )

    result = _verify_with(conn, repo, _ProbeRunner(base, current, repo))
    _assert_invalid(conn, result, "origin_outside_worktree")


def test_namespace_empty_dir_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    _namespace_repo(repo)
    (repo / "empty").mkdir()
    (repo / "empty" / "nspkg").mkdir()

    def base(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"ns": _module(None, _dir(cwd, "pkg/ns"))}, fail=True)

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"ns": _module(None, _dir(cwd, "empty/nspkg"))}, fail=False)

    result = _verify_with(conn, repo, _ProbeRunner(base, current, repo))
    _assert_invalid(conn, result, "namespace_empty")


def test_namespace_two_paths_inside_ok(conn: sqlite3.Connection, repo: Path) -> None:
    _namespace_repo(repo, two=True)

    def base(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {"ns": _module(None, _dir(cwd, "pkg_a/ns"), _dir(cwd, "pkg_b/ns"))},
            fail=True,
        )

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {"ns": _module(None, _dir(cwd, "pkg_a/ns"), _dir(cwd, "pkg_b/ns"))},
            fail=False,
        )

    result = _verify_with(conn, repo, _ProbeRunner(base, current, repo))
    assert result.status == "verified"


@pytest.mark.skipif(sys.platform != "win32", reason="junction only on Windows")
def test_junction_inside_pointing_outside_invalid(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    target = tmp_path / "junction_target"
    target.mkdir()
    (target / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _append_gitignore(repo, "vendor/\n")
    _commit_all(repo, "ignore vendor junction")
    _make_junction(repo / "vendor", target)

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {"calc": _module(_raw(cwd, "vendor/calc.py"))},
            fail=False,
        )

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "origin_outside_worktree")


@pytest.mark.skipif(sys.platform != "win32", reason="junction only on Windows")
def test_broken_junction_invalid_no_crash(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    target = tmp_path / "broken_target"
    target.mkdir()
    (target / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _append_gitignore(repo, "broken/\n")
    _commit_all(repo, "ignore broken junction")
    link = repo / "broken"
    _make_junction(link, target)
    shutil.rmtree(target)
    assert os.path.lexists(link)
    assert not link.exists()

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {"calc": _module(_raw(cwd, "broken/calc.py"))},
            fail=False,
        )

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "origin_unresolvable")


def test_prefix_wt_vs_wt2_outside(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _build_repo(tmp_path / "wt")
    outside = tmp_path / "wt2" / "calc.py"
    outside.parent.mkdir()
    outside.write_text("VALUE = 1\n", encoding="utf-8")

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"calc": _module(str(outside.resolve()))}, fail=False)

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "origin_outside_worktree")


def test_different_drive_invalid_no_crash() -> None:
    predicate = getattr(intent, "_is_within", None)
    assert callable(predicate), "intent._is_within must exist as a pure path predicate"
    assert predicate(PureWindowsPath("D:/x/calc.py"), PureWindowsPath("C:/wt")) is False


def test_case_insensitive_path_inside() -> None:
    predicate = getattr(intent, "_is_within", None)
    assert callable(predicate), "intent._is_within must exist as a pure path predicate"
    assert predicate(PureWindowsPath("c:/worktree/Calc.py"), PureWindowsPath("C:/WorkTree")) is True


def test_invalid_base_ref_raises_git_error(conn: sqlite3.Connection, repo: Path) -> None:
    from c5t.verification.loop import cli

    created = intent.new_intent(conn, _fix_spec(), repo=repo)
    with _env("C5T_DB", _db_path(conn)):
        code = cli.main(
            [
                "intent",
                "verify",
                "--id",
                created.intent_id,
                "--base",
                "no-such-ref",
                "--repo",
                str(repo),
            ]
        )
    assert code == 4
    payload = _event_json(conn, created.intent_id, "verify_error")
    assert payload.get("reason") == "git_ref_invalid"
    _assert_open_without_proof(conn, created.intent_id)


def test_verify_event_has_structured_origin_evidence(conn: sqlite3.Connection, repo: Path) -> None:
    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, _ok_current, repo))
    assert result.status == "verified"
    payload = _event_json(conn, result.intent_id, "verified")
    assert payload.get("packages_base") == ["calc"]
    assert payload.get("packages_current") == ["calc"]
    origin_mode = payload.get("origin_mode")
    assert isinstance(origin_mode, str) and origin_mode
    origins = payload.get("origins")
    assert isinstance(origins, dict)
    record = cast(dict[str, object], origins).get("calc")
    assert isinstance(record, dict)
    module = cast(dict[str, object], record)
    assert module.get("file") == _origin(repo)
    assert module.get("path") == []
    stored = intent.get_intent(conn, result.intent_id)
    proof = intent.Proof(base_sha=stored.base_sha, scope_sha=stored.scope_sha)
    assert [field.name for field in dataclasses.fields(intent.Proof)] == [
        "base_sha",
        "scope_sha",
    ]
    assert not hasattr(proof, "origin")


def test_current_swaps_to_new_package_only_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    (repo / "ext.py").write_text("VALUE = 0\n", encoding="utf-8")
    _set_pyproject(repo, '["calc"]')
    _commit_all(repo, "committed calc and ext")
    _set_pyproject(repo, '["calc", "ext"]')

    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(cwd, {"ext": _module(_origin(cwd, "ext.py"))}, fail=False)

    result = _verify_with(
        conn,
        repo,
        _ProbeRunner(_ok_base, current, repo),
        scope=("calc.py", "pyproject.toml"),
    )
    _assert_invalid(conn, result, "imported_intersection_empty")


def test_synthetic_module_under_prefix_invalid(conn: sqlite3.Connection, repo: Path) -> None:
    def current(cwd: Path, command: str, index: int) -> tuple[dict[str, object], int]:
        return _probe(
            cwd,
            {
                "calc": _module(_origin(cwd)),
                "calc.fake": {"file": None, "path": []},
            },
            fail=False,
        )

    result = _verify_with(conn, repo, _ProbeRunner(_ok_base, current, repo))
    _assert_invalid(conn, result, "synthetic_module")


def _real_probe_payload(cwd: Path, packages: list[str]) -> dict[str, object]:
    command = f'"{sys.executable}" -m pytest tests/test_probe_dummy.py -q'
    results = intent._run_probe([command], cwd, intent.run_command, packages)
    assert len(results) == 1
    returncode, payload = results[0]
    assert returncode == 0
    assert payload is not None
    return payload


def _probe_record(payload: dict[str, object], name: str) -> dict[str, object]:
    origins = payload.get("origins")
    assert isinstance(origins, dict), origins
    record = cast(dict[str, object], origins).get(name)
    assert isinstance(record, dict), record
    return cast(dict[str, object], record)


def test_probe_namespace_empty_dir(tmp_path: Path) -> None:
    root = tmp_path / "probe_empty"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_probe_dummy.py").write_text(
        "import nspkg\n\n\ndef test_ok():\n    assert True\n", encoding="utf-8"
    )
    (root / "nspkg").mkdir()
    payload = _real_probe_payload(root, ["nspkg"])
    record = _probe_record(payload, "nspkg")
    assert set(record) == {"file", "path"}
    assert record.get("file") is None
    assert set(cast(list[str], record["path"])) == {str((root / "nspkg").resolve())}


def test_probe_namespace_two_inside_dirs(tmp_path: Path) -> None:
    root = tmp_path / "probe_two"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_probe_dummy.py").write_text(
        "import nspkg\n\n\ndef test_ok():\n    assert True\n", encoding="utf-8"
    )
    first = root / "a" / "nspkg"
    second = root / "b" / "nspkg"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "alpha.py").write_text("VALUE = 0\n", encoding="utf-8")
    (second / "beta.py").write_text("VALUE = 0\n", encoding="utf-8")
    with _env("PYTHONPATH", os.pathsep.join([str(root / "a"), str(root / "b")])):
        payload = _real_probe_payload(root, ["nspkg"])
    record = _probe_record(payload, "nspkg")
    assert set(record) == {"file", "path"}
    assert record.get("file") is None
    assert set(cast(list[str], record["path"])) == {
        str(first.resolve()),
        str(second.resolve()),
    }


def test_probe_synthetic_module_without_file(tmp_path: Path) -> None:
    root = tmp_path / "probe_synthetic"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_probe_dummy.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    (root / "conftest.py").write_text(
        "import sys\nimport types\n\nsys.modules['calc'] = types.ModuleType('calc')\n",
        encoding="utf-8",
    )
    payload = _real_probe_payload(root, ["calc"])
    record = _probe_record(payload, "calc")
    assert record == {"file": None, "path": []}


def test_end_to_end_external_origin_invalid(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    external = tmp_path / "external"
    external.mkdir()
    (external / "ext.py").write_text("VALUE = 0\n", encoding="utf-8")
    (repo / "ext.py").write_text("VALUE = 0\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import calc\nimport ext\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    _set_pyproject(repo, '["calc", "ext"]')
    _commit_all(repo, "declare external package")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "ext.py").unlink()
    with _env("PYTHONPATH", str(external)):
        result = _verify_with(
            conn,
            repo,
            intent.run_command,
            scope=("calc.py", "ext.py", "tests/test_calc.py"),
        )
    _assert_invalid(conn, result, "origin_outside_worktree")


def test_hook_helpers_cover_malformed_paths() -> None:
    with pytest.raises(intent.IntentError):
        intent._staged_entry(["R100", "old.py"], 0)  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(intent.IntentError):
        intent._staged_entry(["C100", "old.py"], 0)  # pyright: ignore[reportPrivateUsage]
    assert intent._mapping_from_payload({}) == {}  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(intent.IntentValidationError):
        intent._codex_patch_paths(["*** Begin Patch", "*** Update File: a.py"])  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(intent.IntentValidationError):
        intent._patch_paths("*** Begin Patch\n*** Exec: x\n*** End Patch")  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(intent.IntentValidationError):
        intent._patch_paths("*** Begin Patch\n*** End Patch")  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(intent.IntentValidationError):
        intent._patch_paths(42)  # pyright: ignore[reportPrivateUsage]


def test_hook_helpers_extract_path_variants() -> None:
    assert intent._unified_header_path("/dev/null") is None  # pyright: ignore[reportPrivateUsage]
    assert intent._unified_header_path("a/foo.py\t2026-01-01") == "foo.py"  # pyright: ignore[reportPrivateUsage]
    assert intent._unified_header_path("b/foo.py") == "foo.py"  # pyright: ignore[reportPrivateUsage]
    patch = "--- a/foo.py\n+++ b/foo.py\n"
    assert intent._patch_paths(patch) == ("foo.py",)  # pyright: ignore[reportPrivateUsage]
    assert intent.extract_path({"tool_input": {"file_path": "foo.py"}}) == "foo.py"
    assert intent.extract_path({"tool_input": {"file_path": "a", "path": "b"}}) is None
    assert intent._edits_paths({"edits": [{"path": "a.py"}, {}]}) == ["a.py"]  # pyright: ignore[reportPrivateUsage]
    assert intent._hook_tool({"input": {}}) is None  # pyright: ignore[reportPrivateUsage]


def test_hook_payload_rejects_missing_tool(conn: sqlite3.Connection, repo: Path) -> None:
    result = intent.check_hook_payload(conn, {}, repo=repo)
    assert result.allowed is False
    assert "missing or invalid tool" in result.reason
