"""B8 anti-gaming in verify (the owner's choice A, 13/12): a finding holds for their signature.

A change that would verify but adds a skip, an except-pass, a looser tolerance, an
assert-less test or a mock of the unit under test is not verified: it waits, open, until a
valid attestation is consumed. A change that fails on its own still fails; a clean one
still verifies.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from collections.abc import Generator
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import attest, db, intent

SKIPPED_TEST = "import pytest\n\n\n@pytest.mark.skip\ndef test_calc():\n    assert True\n"
CLEAN_TEST = "def test_calc():\n    assert 1 == 1\n"


@pytest.fixture(autouse=True)
def _attest_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_ATTEST_KEY", str(tmp_path / "attest.key"))


def _git(repo: Path, *args: str) -> str:
    result = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    _git(root, "init", "-q")
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "t@example.invalid"),
        ("core.autocrlf", "false"),
    ):
        _git(root, "config", key, value)
    (root / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n", encoding="utf-8"
    )
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base: calc and a red test")
    return root


@pytest.fixture
def conn(tmp_path: Path) -> Generator[sqlite3.Connection, None, None]:
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection)
    yield connection
    connection.close()


def _runner(rc: int) -> intent._RUNNER:  # pyright: ignore[reportPrivateUsage]
    def run(_command: str, _cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], rc, "", "")

    return run


def _feature(conn: sqlite3.Connection, repo: Path, test_source: str) -> intent.Intent:
    """A feature adding tests/test_new.py with `test_source`, staged."""
    (repo / "tests" / "test_new.py").write_text(test_source, encoding="utf-8")
    _git(repo, "add", "tests/test_new.py")
    spec = intent.IntentSpec("feature", "new test", ("tests/test_new.py",), tests=("pytest -q",))
    return intent.new_intent(conn, spec, repo=repo)


def _sign(repo: Path, intent_id: str) -> None:
    record: dict[str, object] = {
        "intent_id": intent_id,
        "tree_sha": _git(repo, "write-tree"),
        "base_commit": _git(repo, "rev-parse", "HEAD"),
        "approved_by": "Owner",
        "exit_code": 0,
        "allowed_paths": [],
        "reason": "anti-gaming test attestation",
    }
    record["mac"] = attest._sign(record, attest.load_key(create=True))  # pyright: ignore[reportPrivateUsage]
    path = attest.attestation_path(repo, intent_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")


def _actions(conn: sqlite3.Connection, intent_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT action FROM change_intent_events WHERE intent_id = ? ORDER BY event_id",
        (intent_id,),
    ).fetchall()
    return [str(row[0]) for row in rows]


def test_a_clean_change_still_verifies(repo: Path, conn: sqlite3.Connection) -> None:
    created = _feature(conn, repo, CLEAN_TEST)
    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_runner(0))
    assert result.status == "verified"


def test_a_finding_holds_the_change_open_for_a_signature(
    repo: Path, conn: sqlite3.Connection
) -> None:
    created = _feature(conn, repo, SKIPPED_TEST)
    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_runner(0))
    assert result.status == intent.INDETERMINATE
    assert result.detail.startswith(intent.ANTIGAMING_HELD)
    assert "tests/test_new.py:4 AG3-new-skip" in result.detail
    assert intent.get_intent(conn, created.intent_id).status == "open"
    assert "reopened" in _actions(conn, created.intent_id)
    check = intent.check_staged(conn, repo=repo)
    assert not check.allowed


def test_a_finding_does_not_rescue_a_failing_change(repo: Path, conn: sqlite3.Connection) -> None:
    created = _feature(conn, repo, SKIPPED_TEST)
    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_runner(1))
    assert result.status == "failed"


def test_a_signed_finding_can_commit(repo: Path, conn: sqlite3.Connection) -> None:
    created = _feature(conn, repo, SKIPPED_TEST)
    _sign(repo, created.intent_id)
    result = intent.verify_intent(conn, created.intent_id, repo=repo, runner=_runner(0))
    assert result.status == intent.INDETERMINATE
    assert "attestation_consumed" in _actions(conn, created.intent_id)
    assert intent.check_staged(conn, repo=repo).allowed


def _fix_with_except_pass(conn: sqlite3.Connection, repo: Path) -> intent.Intent:
    """A real red->green fix of calc.VALUE that also adds an except-pass (AG1)."""
    (repo / "calc.py").write_text(
        "VALUE = 1\n\ntry:\n    import json\nexcept Exception:\n    pass\n", encoding="utf-8"
    )
    _git(repo, "add", "calc.py")
    spec = intent.IntentSpec(
        "fix",
        "make it green",
        ("calc.py",),
        hypothesis="calc starts at 0",
        evidence="calc.py:1",
        tests=(f'"{sys.executable}" -m pytest -q -p no:cacheprovider tests/test_calc.py',),
    )
    return intent.new_intent(conn, spec, repo=repo)


def test_a_fix_with_a_finding_is_held_after_red_to_green(
    repo: Path, conn: sqlite3.Connection
) -> None:
    created = _fix_with_except_pass(conn, repo)
    result = intent.verify_intent(conn, created.intent_id, repo=repo)
    assert result.status == intent.INDETERMINATE
    assert "calc.py:5 AG1-except-pass" in result.detail
    assert intent.get_intent(conn, created.intent_id).status == "open"


def test_a_signed_fix_with_a_finding_can_commit(repo: Path, conn: sqlite3.Connection) -> None:
    created = _fix_with_except_pass(conn, repo)
    _sign(repo, created.intent_id)
    result = intent.verify_intent(conn, created.intent_id, repo=repo)
    assert result.status == intent.INDETERMINATE
    assert result.detail.startswith(intent.ANTIGAMING_HELD)
    assert "attestation_consumed" in _actions(conn, created.intent_id)
    assert intent.check_staged(conn, repo=repo).allowed
