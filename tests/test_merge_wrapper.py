"""Test merge wrapper, including merge fast forwards main and tags the branch tip."""

from __future__ import annotations

import argparse
import io
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, merge

ROOT = Path(__file__).resolve().parents[1]


class _TTY(io.StringIO):
    """A stream that claims to be a terminal and answers the confirmation prompt."""

    def isatty(self) -> bool:
        return True


@pytest.fixture
def conn(migrated_db: Path):
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run_tool(["git", *args], cwd=repo, check=check, capture_output=True, text=True)


def _rev(repo: Path, ref: str) -> str:
    return _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()


def _branch(repo: Path) -> str:
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def _commit(repo: Path, path: str, text: str, message: str, *, intent_id: str | None = None) -> str:
    (repo / path).write_text(text, encoding="utf-8")
    _git(repo, "add", path)
    body = message if intent_id is None else f"{message}\n\nIntent: {intent_id}"
    _git(repo, "commit", "-qm", body)
    return _rev(repo, "HEAD")


def _verified_commit(conn, repo: Path, *, trailer: bool = True) -> str:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "Chore", ("calc.py",)), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    verified = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert verified.status == "verified"
    return _commit(
        repo,
        "calc.py",
        "VALUE = 1\n",
        "in scope",
        intent_id=created.intent_id if trailer else None,
    )


def _db_path(conn) -> Path:
    return Path(str(conn.execute("PRAGMA database_list").fetchone()[2]))


def _run(
    conn,
    repo: Path,
    *,
    answer: str = "y\n",
    env: dict[str, str] | None = None,
    branch: str | None = None,
    tag: str | None = None,
):
    out = _TTY()
    args = argparse.Namespace(repo=repo, branch=branch, base="main", tag=tag)
    code = merge.run(
        args,
        stdin=_TTY(answer),
        stdout=out,
        env={} if env is None else env,
        db_path=_db_path(conn),
    )
    return code, out.getvalue()


def _tags(repo: Path) -> list[str]:
    return _git(repo, "tag", "--list").stdout.split()


def _no_changes(repo: Path, branch: str, main_before: str, tag: str) -> None:
    assert _branch(repo) == branch
    assert _rev(repo, "main") == main_before
    assert tag not in _tags(repo)


def test_merge_fast_forwards_main_and_tags_the_branch_tip(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    tip = _verified_commit(conn, repo)
    code, output = _run(conn, repo)
    tag = merge._tag_name("feat/merge")  # pyright: ignore[reportPrivateUsage]
    assert code == merge.EXIT_OK
    assert _branch(repo) == "main"
    assert _rev(repo, "main") == tip != main_before
    assert _rev(repo, tag) == main_before
    assert "no push" in output
    assert _git(repo, "for-each-ref", "refs/remotes", "--format=%(refname)").stdout == ""


def test_merge_refuses_without_confirmation(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    tip = _verified_commit(conn, repo)
    code, _ = _run(conn, repo, answer="n\n")
    tag = merge._tag_name("feat/merge")  # pyright: ignore[reportPrivateUsage]
    assert code == merge.EXIT_REFUSED
    assert _rev(repo, "feat/merge") == tip
    _no_changes(repo, "feat/merge", main_before, tag)


def test_merge_refuses_non_tty_in_process(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    _verified_commit(conn, repo)
    args = argparse.Namespace(repo=repo, branch=None, base="main", tag=None)
    code = merge.run(
        args,
        stdin=io.StringIO("y\n"),
        stdout=io.StringIO(),
        env={},
        db_path=_db_path(conn),
    )
    assert code == merge.EXIT_REFUSED
    _no_changes(repo, "feat/merge", main_before, merge._tag_name("feat/merge"))


def test_guard_runs_before_the_database_is_touched(tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"
    args = argparse.Namespace(repo=tmp_path, branch=None, base="main", tag=None)
    code = merge.run(args, stdin=io.StringIO(), stdout=io.StringIO(), env={}, db_path=missing)
    assert code == merge.EXIT_REFUSED
    assert not missing.exists()


def test_merge_refuses_agent_marker_even_with_a_tty(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    _verified_commit(conn, repo)
    code, _ = _run(conn, repo, env={"CLAUDECODE": "1"})
    assert code == merge.EXIT_REFUSED
    _no_changes(repo, "feat/merge", main_before, merge._tag_name("feat/merge"))


def test_cli_merge_refuses_a_piped_caller_end_to_end(migrated_db: Path, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    environment = {
        key: value for key, value in os.environ.items() if key not in merge.AGENT_ENV_MARKERS
    }
    environment["PYTHONPATH"] = str(ROOT / "src")
    environment["C5T_DB"] = str(migrated_db)
    completed = run_tool(
        [sys.executable, "-m", "c5t.verification.loop.cli", "merge", "--repo", str(repo)],
        cwd=ROOT,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == merge.EXIT_REFUSED
    assert "human-only" in completed.stderr
    _no_changes(repo, "feat/merge", main_before, merge._tag_name("feat/merge"))


def test_merge_denies_a_branch_without_an_intent_trailer(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    _verified_commit(conn, repo, trailer=False)
    code, _ = _run(conn, repo)
    assert code == merge.EXIT_BLOCKED
    _no_changes(repo, "feat/merge", main_before, merge._tag_name("feat/merge"))


def test_merge_refuses_a_base_that_cannot_fast_forward(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    _verified_commit(conn, repo)
    _git(repo, "switch", "-q", "main")
    _commit(repo, "other.py", "OTHER = 1\n", "advance main")
    _git(repo, "switch", "-q", "feat/merge")
    main_before = _rev(repo, "main")
    code, _ = _run(conn, repo)
    assert code == merge.EXIT_ERROR
    _no_changes(repo, "feat/merge", main_before, merge._tag_name("feat/merge"))


def test_merge_refuses_an_existing_tag(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    tip = _verified_commit(conn, repo)
    _git(repo, "tag", "-a", "taken", "-m", "taken")
    main_before = _rev(repo, "main")
    code, _ = _run(conn, repo, tag="taken")
    assert code == merge.EXIT_ERROR
    assert _branch(repo) == "feat/merge"
    assert _rev(repo, "main") == main_before
    assert _rev(repo, "taken") == tip


def test_merge_refuses_a_detached_head(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    _verified_commit(conn, repo)
    _git(repo, "switch", "--detach", "-q", "HEAD")
    code, _ = _run(conn, repo)
    assert code == merge.EXIT_ERROR
    assert _rev(repo, "main") == main_before
    assert _git(repo, "tag", "--list").stdout.split() == []


def test_merge_refuses_a_branch_that_is_not_checked_out(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    main_before = _rev(repo, "main")
    _verified_commit(conn, repo)
    code, _ = _run(conn, repo, branch="other")
    assert code == merge.EXIT_ERROR
    _no_changes(repo, "feat/merge", main_before, merge._tag_name("feat/merge"))


def test_agent_shell_cannot_reach_merge_but_can_read_merge_check(conn, make_repo) -> None:
    repo = make_repo("feat/merge")
    blocked = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "tool_input": {"command": "c5t merge --base main"}},
        repo=repo,
        host="claude",
    )
    allowed = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "tool_input": {"command": "c5t merge-check --base main"}},
        repo=repo,
        host="claude",
    )
    assert blocked.allowed is False
    assert allowed.allowed is True


def test_tag_name_slugifies_the_branch_and_pins_the_day() -> None:
    name = merge._tag_name("feat/merge.2", date(2026, 12, 3))  # pyright: ignore[reportPrivateUsage]
    assert name == "pre-merge-feat-merge-2-20261203"
