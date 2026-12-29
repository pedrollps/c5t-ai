"""D1 for every kind: a judge-surface change never verifies without a human attestation.

Before this rule only `fix` checked JUDGE_SURFACE, so a feature/refactor/chore/spike/metric
intent could edit the loop verifier and pass `verified` and `check --staged` ALLOW.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import attest, db, intent

METRIC = {
    "metric_name": "m",
    "metric_unit": "u",
    "baseline": "1",
    "target": "2",
    "comparator": ">=",
    "method": "x",
}


@pytest.fixture(autouse=True)
def _attest_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_ATTEST_KEY", str(tmp_path / "attest.key"))


def _git(repo: Path, *args: str) -> str:
    result = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "src/c5t/verification/loop").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    for rel in (
        "README.md",
        "src/c5t/verification/loop/verifier.py",
        "src/c5t/verification/loop/gate.py",
        "pyproject.toml",
    ):
        (root / rel).write_text("base\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    return root


@pytest.fixture
def conn(tmp_path: Path) -> Generator[sqlite3.Connection, None, None]:
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection)
    yield connection
    connection.close()


def _green(_command: str, _cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 0, "", "")


def _change(repo: Path, kind: str, rel: str) -> tuple[str, ...]:
    """Stage `rel`; a loop feature also needs a test change, or it fails anyway."""
    paths = (rel, "tests/test_v.py") if kind == "feature" else (rel,)
    for path in paths:
        (repo / path).parent.mkdir(exist_ok=True)
        (repo / path).write_text("changed = 1\n", encoding="utf-8")
    _git(repo, "add", *paths)
    return paths


def _open(conn: sqlite3.Connection, kind: str, paths: tuple[str, ...]) -> intent.Intent:
    extra = METRIC if kind in {"physics", "perf"} else {}
    return intent.new_intent(
        conn,
        intent.IntentSpec(
            kind=kind,
            title=f"{kind} edits {paths[0]}",
            scope=paths,
            hypothesis="h",
            evidence="e:1",
            tests=("pytest -q",),
            **extra,
        ),
    )


def _actions(conn: sqlite3.Connection, intent_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT action FROM change_intent_events WHERE intent_id = ? ORDER BY event_id",
        (intent_id,),
    ).fetchall()
    return [str(row[0]) for row in rows]


@pytest.mark.parametrize(
    ("kind", "rel"),
    [
        ("feature", "src/c5t/verification/loop/verifier.py"),
        ("refactor", "src/c5t/verification/loop/gate.py"),
        ("chore", "conftest.py"),
        ("chore", "pyproject.toml"),
        ("spike", "src/c5t/verification/loop/verifier.py"),
        ("physics", "src/c5t/verification/loop/verifier.py"),
    ],
)
def test_surface_change_is_indeterminate_for_every_kind(
    repo: Path, conn: sqlite3.Connection, kind: str, rel: str
) -> None:
    created = _open(conn, kind, _change(repo, kind, rel))
    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_green)
    assert (result.status, result.reason) == (intent.INDETERMINATE, "judge_surface_changed")
    assert rel in result.detail
    assert intent.get_intent(conn, created.intent_id).status == "open"
    check = intent.check_staged(conn, repo=repo)
    assert not check.allowed
    assert "verify before commit" in check.reason


def test_feature_with_a_valid_attestation_can_commit(repo: Path, conn: sqlite3.Connection) -> None:
    created = _open(
        conn, "feature", _change(repo, "feature", "src/c5t/verification/loop/verifier.py")
    )
    record: dict[str, object] = {
        "intent_id": created.intent_id,
        "tree_sha": _git(repo, "write-tree"),
        "base_commit": _git(repo, "rev-parse", "HEAD")[:7],
        "approved_by": "Owner",
        "exit_code": 0,
        "allowed_paths": [],
        "reason": "D1 test attestation",
    }
    record["mac"] = attest._sign(record, attest.load_key(create=True))  # pyright: ignore[reportPrivateUsage]
    path = attest.attestation_path(repo, created.intent_id)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(record), encoding="utf-8")

    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_green)
    assert result.reason == "judge_surface_changed"
    assert "attestation_consumed" in _actions(conn, created.intent_id)
    check = intent.check_staged(conn, repo=repo)
    assert check.allowed, check.reason
    assert check.reason == f"attestation accepted for {created.intent_id}"


def test_feature_outside_the_surface_still_verifies(repo: Path, conn: sqlite3.Connection) -> None:
    created = _open(conn, "feature", _change(repo, "feature", "README.md"))
    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_green)
    assert (result.status, result.detail) == ("verified", "declared tests pass")
    assert intent.check_staged(conn, repo=repo).allowed


def _red(_command: str, _cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 1, "", "")


@pytest.fixture
def judged_repo(repo: Path) -> Path:
    """A base that carries the judge, as c5t-core does: the declared tests must run."""
    probe = Path(intent.__file__).with_name("pytest_probe.py").read_bytes()
    (repo / "src/c5t/verification/loop" / "pytest_probe.py").write_bytes(probe)
    (repo / "src/c5t/verification/loop" / "judge_entry.py").write_text("base\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text('[tool.c5t]\npackages = ["c5t"]\n', "utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "judge in base")
    return repo


@pytest.mark.parametrize(
    ("kind", "rel"),
    [("feature", "src/c5t/verification/loop/verifier.py"), ("chore", "conftest.py")],
)
def test_surface_change_runs_the_declared_tests_first(
    judged_repo: Path, conn: sqlite3.Connection, kind: str, rel: str
) -> None:
    red = _open(conn, kind, _change(judged_repo, kind, rel))
    result = intent.verify_intent(conn, red.intent_id, repo=judged_repo, runner=_red)
    assert result.status == "failed"
    assert "declared test still fails (rc=1)" in result.detail
    assert intent.get_intent(conn, red.intent_id).status == "failed"

    intent.reopen_intent(conn, red.intent_id, reason="tests fixed")
    result = intent.verify_intent(conn, red.intent_id, repo=judged_repo, runner=_green)
    assert (result.status, result.reason) == (intent.INDETERMINATE, "judge_surface_changed")


@pytest.mark.parametrize("red", ["first", "second"])
def test_surface_change_fails_when_any_declared_test_command_fails(
    judged_repo: Path, conn: sqlite3.Connection, red: str
) -> None:
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="feature",
            title="two test commands",
            scope=_change(judged_repo, "feature", "src/c5t/verification/loop/verifier.py"),
            hypothesis="h",
            evidence="e:1",
            tests=("pytest -q first", "pytest -q second"),
        ),
    )

    def runner(command: str, _cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], int(command.endswith(red)), "", "")

    result = intent.verify_intent(conn, created.intent_id, repo=judged_repo, runner=runner)
    assert (result.status, result.reason) == ("failed", "")
    assert "declared test still fails (rc=1)" in result.detail
