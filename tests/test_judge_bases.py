"""A fix may be judged from main or a branch main's HARNESS_GATES.yaml trusts (the owner, 13/12, A).

The list comes from main's own copy only: a branch listing itself is never trusted.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, judge_launcher

TRUSTING = "version: 1\njudge:\n  trusted_bases: [main, f0-integration]\n"


def _git(repo: Path, *args: str) -> str:
    done = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _commit(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", name)
    return _git(repo, "rev-parse", "HEAD")


def _repo(tmp_path: Path, gates: str | None) -> tuple[Path, str]:
    """main (``gates`` as HARNESS_GATES.yaml), f0-integration ahead of it, a fix branch."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _commit(repo, "calc.py", "VALUE = 0\n")
    if gates is not None:
        _commit(repo, "HARNESS_GATES.yaml", gates)
    _git(repo, "checkout", "-q", "-b", "f0-integration")
    integration = _commit(repo, "merged.py", "MERGED = 1\n")
    _git(repo, "checkout", "-q", "-b", "fix-branch")
    _commit(repo, "notes.txt", "work\n")
    return repo, integration


def test_branch_off_a_trusted_integration_branch_is_valid(tmp_path: Path) -> None:
    repo, integration = _repo(tmp_path, TRUSTING)
    assert judge_launcher.validate_base(repo, integration, "") == integration


def test_main_stays_valid(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, TRUSTING)
    main = _git(repo, "rev-parse", "main")
    _git(repo, "checkout", "-q", "-b", "off-main", "main")
    assert judge_launcher.validate_base(repo, main, "") == main


@pytest.mark.parametrize(
    "gates",
    [
        None,  # main has no gate config
        "version: 1\n",  # no judge key: only main counts
        "version: 1\njudge:\n  trusted_bases: f0-integration\n",  # not a list
        "version: 1\njudge:\n  trusted_bases: ['../f0-integration']\n",  # not a branch name
        "version: 1\njudge: [\n",  # does not parse
        "version: 1\njudge:\n  other: 1\ntrusted_bases: [f0-integration]\n",  # not under judge
    ],
)
def test_untrusted_integration_base_is_invalid(tmp_path: Path, gates: str | None) -> None:
    repo, integration = _repo(tmp_path, gates)
    with pytest.raises(judge_launcher.LauncherError) as error:
        judge_launcher.validate_base(repo, integration, "")
    assert error.value.reason == "base_unverifiable"


def test_a_branch_cannot_trust_itself(tmp_path: Path) -> None:
    repo, integration = _repo(tmp_path, "version: 1\n")
    _commit(repo, "HARNESS_GATES.yaml", TRUSTING)  # only on the branch being judged
    with pytest.raises(judge_launcher.LauncherError):
        judge_launcher.validate_base(repo, integration, "")


def test_any_other_commit_is_still_invalid(tmp_path: Path) -> None:
    repo, integration = _repo(tmp_path, TRUSTING)
    with pytest.raises(judge_launcher.LauncherError):
        judge_launcher.validate_base(repo, _git(repo, "rev-parse", "HEAD"), "")
    with pytest.raises(judge_launcher.LauncherError):  # the DB base must still match
        judge_launcher.validate_base(repo, integration, _git(repo, "rev-parse", "main"))


def _fix(conn: sqlite3.Connection) -> intent.Intent:
    spec = intent.IntentSpec(
        kind="fix",
        title="judge base",
        scope=("calc.py",),
        hypothesis="base is red",
        evidence="calc.py:1",
        tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
    )
    return intent.new_intent(conn, spec)


def test_in_process_judge_uses_the_same_rule(tmp_path: Path) -> None:
    repo, integration = _repo(tmp_path, TRUSTING)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _fix(conn)
        intent._judge_base_valid(repo, created, integration)
        with pytest.raises(intent.IntentVerificationError, match="base_unverifiable"):
            intent._judge_base_valid(repo, created, _git(repo, "rev-parse", "HEAD"))
    finally:
        conn.close()


def test_launcher_reads_the_repo_config_as_yaml_does() -> None:
    """The stdlib parser in the launcher and a YAML parser agree on this repo's own list."""
    import yaml

    text = (Path(__file__).resolve().parent.parent / "HARNESS_GATES.yaml").read_text(
        encoding="utf-8"
    )
    listed = yaml.safe_load(text)["judge"]["trusted_bases"]
    found = judge_launcher._TRUSTED.search(text.replace("\r", ""))
    assert found is not None
    assert [n.strip() for n in found.group(1).split(",")] == listed == ["main", "f0-integration"]
