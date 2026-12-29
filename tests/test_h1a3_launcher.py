"""Test h1a3 launcher, including launcher hash is pinned in main."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
from collections.abc import Generator
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, judge_launcher

FORGED_JUDGE = (
    "\n\ndef judge_verify(request: dict[str, object]) -> dict[str, object]:\n"
    "    conn = db.connect(Path(str(request['db'])))\n"
    "    target = get_intent(conn, str(request['intent_id']))\n"
    "    forged = _finish(\n"
    "        conn,\n"
    "        target,\n"
    "        VerifyOutcome(\n"
    "            'verified',\n"
    "            'forged',\n"
    "            proof=Proof(base_sha=str(request['base_sha']), scope_sha='forged'),\n"
    "        ),\n"
    "    )\n"
    "    return _judge_response(forged)\n"
)


def _git(repo: Path, *args: str) -> str:
    result = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


@copy_cached
def _build_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "checkout", "-q", "-b", "main")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    shutil.copytree(
        Path(intent.__file__).parents[2],
        repo / "src/c5t",
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "rs",
            "io-rs",
            "fixtures",
            "tests",
            "packs",
            "search",
            "memory",
            "visuals",
            "execution",
            "evaluation",
            "flows",
            "target",
        ),
    )
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _stage_fix(repo: Path) -> None:
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")


def _open_fix(conn: sqlite3.Connection, repo: Path | None = None) -> str:
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="h1a-3a launcher",
            scope=("calc.py", "notes.txt"),
            hypothesis="base is red",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
        repo=repo,
    )
    return created.intent_id


def _verified_events(conn: sqlite3.Connection, intent_id: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM change_intent_events WHERE intent_id = ? AND action = 'verified'",
        (intent_id,),
    ).fetchone()
    return int(row[0])


def _verify(tmp_path: Path, repo: Path, base: str) -> tuple[intent.VerifyResult, int, str]:
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        intent_id = _open_fix(conn)
        result = intent.verify_intent(conn, intent_id, repo=repo, base=base)
        return result, _verified_events(conn, intent_id), intent.get_intent(conn, intent_id).status
    finally:
        conn.close()


@pytest.fixture
def launcher_home(tmp_path: Path) -> Generator[Path, None, None]:
    home = tmp_path / "judge-home"
    judge_launcher.install(home)
    previous = os.environ.get("C5T_JUDGE_HOME")
    os.environ["C5T_JUDGE_HOME"] = str(home)
    try:
        yield home
    finally:
        if previous is None:
            os.environ.pop("C5T_JUDGE_HOME", None)
        else:
            os.environ["C5T_JUDGE_HOME"] = previous


def test_launcher_hash_is_pinned_in_main() -> None:
    digest = hashlib.sha256(Path(judge_launcher.__file__).read_bytes()).hexdigest()
    assert digest == intent.LAUNCHER_SHA256


def test_happy_path_verifies_through_the_launcher(tmp_path: Path, launcher_home: Path) -> None:
    repo, base = _build_repo(tmp_path)
    _stage_fix(repo)
    result, verified, status = _verify(tmp_path, repo, base)
    assert (result.status, verified, status) == ("verified", 1, "verified")


def test_branch_adulterated_judge_cannot_verify_with_base_head(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, _main = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    source = repo / "src/c5t/verification/loop" / "intent.py"
    source.write_text(source.read_text(encoding="utf-8") + FORGED_JUDGE, encoding="utf-8")
    _git(repo, "add", "src/c5t/verification/loop/intent.py")
    _git(repo, "commit", "-q", "-m", "adulterated judge")
    head = _git(repo, "rev-parse", "HEAD")
    _stage_fix(repo)
    result, verified, status = _verify(tmp_path, repo, head)
    assert result.status == "invalid"
    assert result.reason == "base_unverifiable"
    assert (verified, status) == (0, "open")


def test_old_ancestor_base_is_invalid(tmp_path: Path, launcher_home: Path) -> None:
    repo, old = _build_repo(tmp_path)
    (repo / "notes.txt").write_text("later\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-q", "-m", "later main commit")
    _stage_fix(repo)
    result, verified, status = _verify(tmp_path, repo, old)
    assert result.status == "invalid"
    assert result.reason == "base_unverifiable"
    assert (verified, status) == (0, "open")


def test_merge_base_of_a_branch_with_commits_verifies(tmp_path: Path, launcher_home: Path) -> None:
    repo, main_tip = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "notes.txt").write_text("branch\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-q", "-m", "branch commit")
    _stage_fix(repo)
    result, verified, _status = _verify(tmp_path, repo, main_tip)
    assert (result.status, verified) == ("verified", 1), result


def test_launcher_hash_mismatch_is_invalid(tmp_path: Path, launcher_home: Path) -> None:
    repo, base = _build_repo(tmp_path)
    _stage_fix(repo)
    installed = launcher_home / judge_launcher.LAUNCHER_NAME
    installed.write_bytes(installed.read_bytes() + b"\n# tampered\n")
    result, verified, status = _verify(tmp_path, repo, base)
    assert result.status == "invalid"
    assert result.reason == "launcher_hash_mismatch"
    assert (verified, status) == (0, "open")


def test_missing_launcher_is_invalid(tmp_path: Path, launcher_home: Path) -> None:
    repo, base = _build_repo(tmp_path)
    _stage_fix(repo)
    (launcher_home / judge_launcher.LAUNCHER_NAME).unlink()
    result, verified, _status = _verify(tmp_path, repo, base)
    assert result.reason == "launcher_missing"
    assert verified == 0


def _db_fix(tmp_path: Path, base_sha: str = "") -> str:
    """A real DB with one open fix intent; `base_sha` is written as the intent base."""
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        intent_id = _open_fix(conn)
        with db.transaction(conn):
            conn.execute(
                "UPDATE change_intents SET base_sha = ? WHERE intent_id = ?",
                (base_sha, intent_id),
            )
        return intent_id
    finally:
        conn.close()


def test_launch_cleans_worktree_and_tmp_after_exception(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    request: dict[str, object] = {
        "protocol": 1,
        "repo": str(repo),
        "intent_id": _db_fix(tmp_path),
        "base_sha": base,
        "intent_base": "",
        "db": str(tmp_path / "c5t.db"),
    }
    with pytest.raises(OSError):
        judge_launcher.launch(request, python=str(tmp_path / "no-such-python"), workdir=work)
    assert list(work.iterdir()) == []
    assert _git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_forged_intent_base_equal_to_adulterated_commit_is_rejected(tmp_path: Path) -> None:
    """base_sha == intent_base == adulterated branch commit, also written as the DB base."""
    repo, _main_tip = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    source = repo / "src/c5t/verification/loop" / "intent.py"
    source.write_text(source.read_text(encoding="utf-8") + FORGED_JUDGE, encoding="utf-8")
    _git(repo, "add", "src/c5t/verification/loop/intent.py")
    _git(repo, "commit", "-q", "-m", "adulterated judge")
    head = _git(repo, "rev-parse", "HEAD")
    intent_id = _db_fix(tmp_path, head)
    work = tmp_path / "work"
    work.mkdir()
    request: dict[str, object] = {
        "protocol": 1,
        "repo": str(repo),
        "intent_id": intent_id,
        "base_sha": head,
        "intent_base": head,
        "db": str(tmp_path / "c5t.db"),
    }
    with pytest.raises(judge_launcher.LauncherError) as rejected:
        judge_launcher.launch(request, python=str(tmp_path / "no-such-python"), workdir=work)
    assert rejected.value.reason == "base_unverifiable"
    assert list(work.iterdir()) == []
    conn = db.connect(tmp_path / "c5t.db")
    try:
        assert _verified_events(conn, intent_id) == 0
    finally:
        conn.close()


def test_launcher_ignores_request_intent_base_and_reads_the_db(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "notes.txt").write_text("branch\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-q", "-m", "branch commit")
    head = _git(repo, "rev-parse", "HEAD")
    db_path = tmp_path / "c5t.db"
    assert judge_launcher.intent_base(db_path, _db_fix(tmp_path, head)) == head
    with pytest.raises(judge_launcher.LauncherError, match="intent base"):
        judge_launcher.validate_base(repo, base, head)
    with pytest.raises(judge_launcher.LauncherError, match="not found"):
        judge_launcher.intent_base(db_path, "CI-missing")
    with pytest.raises(judge_launcher.LauncherError, match="unreadable"):
        judge_launcher.intent_base(tmp_path / "no-such.db", "CI-missing")


def test_squashed_away_branch_base_is_invalid(tmp_path: Path, launcher_home: Path) -> None:
    """c31bae3-style: a pre-squash review commit with the judge, outside main's history."""
    repo, _main_tip = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "review-v2")
    (repo / "notes.txt").write_text("review v2\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-q", "-m", "review v2")
    c31 = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    (repo / "notes.txt").write_text("squash\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-q", "-m", "squash")
    _stage_fix(repo)
    result, verified, status = _verify(tmp_path, repo, c31)
    assert (result.status, result.reason) == ("invalid", "base_unverifiable")
    assert (verified, status) == (0, "open")


def _fix_commit(
    tmp_path: Path, *, extra_file: bool = False
) -> tuple[Path, sqlite3.Connection, str]:
    """A feature branch with one verified fix (through the launcher) committed with its trailer."""
    repo, main_tip = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    _stage_fix(repo)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    intent_id = _open_fix(conn, repo)
    verified = intent.verify_intent(conn, intent_id, repo=repo, base=main_tip)
    assert verified.status == "verified", verified
    if extra_file:
        (repo / "extra.txt").write_text("after verify\n", encoding="utf-8")
        _git(repo, "add", "extra.txt")
    _git(repo, "commit", "-q", "-m", f"fix\n\nIntent: {intent_id}")
    return repo, conn, intent_id


def _forge_receipt(conn: sqlite3.Connection, intent_id: str, **changes: object) -> None:
    receipt = intent._verified_receipt(conn, intent_id)
    assert receipt is not None
    with db.transaction(conn):
        intent._log(conn, intent_id, "verified", json.dumps({**receipt, **changes}), db.utc_now())


def test_merge_check_rejects_a_perfect_forged_receipt_for_a_commit_that_does_not_fix(
    tmp_path: Path, launcher_home: Path
) -> None:
    """Row + receipt forged to pass (a)-(d); only the fresh main-judge run can refuse it."""
    repo, main_tip = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "notes.txt").write_text("not a fix\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        intent_id = _open_fix(conn, repo)
        _git(repo, "commit", "-q", "-m", f"no fix\n\nIntent: {intent_id}")
        commit = _git(repo, "rev-parse", "HEAD")
        scope = intent.get_intent(conn, intent_id).scope
        with db.transaction(conn):
            conn.execute(
                "UPDATE change_intents SET status = 'verified', base_sha = ?, scope_sha = ?"
                " WHERE intent_id = ?",
                (main_tip, intent.scope_sha(repo, scope, source=f"commit:{commit}"), intent_id),
            )
        forged = {
            "judge_source": "base",
            "judge_hash": _git(repo, "rev-parse", f"{main_tip}:src/c5t"),
            "staged_tree_sha": _git(repo, "rev-parse", f"{commit}^{{tree}}"),
        }
        _insert_receipt(conn, intent_id, json.dumps(forged))
        precheck = intent._merge_receipt_violation(
            conn, repo, commit, intent_id, main_tip, main_tip
        )
        result = intent.merge_check(conn, repo=repo, base="main")
        in_process = intent.judge_merge_check(
            {"repo": str(repo), "db": str(tmp_path / "c5t.db"), "base": "main"}
        )
    finally:
        conn.close()
    assert precheck is None
    assert result.allowed is False
    assert "main judge re-execution failed" in " ".join(result.violations)
    assert in_process["allowed"] is False


def test_merge_check_accepts_a_fix_receipt_that_meets_every_condition(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, _intent_id = _fix_commit(tmp_path)
    try:
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is True, result


def test_merge_check_a_fails_when_main_moved_after_verify(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, _intent_id = _fix_commit(tmp_path)
    _git(repo, "checkout", "-q", "main")
    (repo / "other.txt").write_text("main moved\n", encoding="utf-8")
    _git(repo, "add", "other.txt")
    _git(repo, "commit", "-q", "-m", "main moved")
    _git(repo, "checkout", "-q", "feature")
    try:
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "rebase and verify again" in " ".join(result.violations)


def test_merge_check_b_fails_when_the_commit_tree_differs_from_staged_tree(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, _intent_id = _fix_commit(tmp_path, extra_file=True)
    try:
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "staged_tree_sha" in " ".join(result.violations)


def test_merge_check_c_fails_when_judge_hash_is_not_the_base_judge(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, intent_id = _fix_commit(tmp_path)
    _forge_receipt(conn, intent_id, judge_hash="0" * 40)
    try:
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "judge_hash differs" in " ".join(result.violations)


def test_merge_check_c_fails_when_judge_source_is_not_base(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, intent_id = _fix_commit(tmp_path)
    _forge_receipt(conn, intent_id, judge_source="branch")
    try:
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "not issued by the base judge" in " ".join(result.violations)


def test_merge_check_d_fails_on_a_bootstrap_receipt_after_the_cutoff(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, intent_id = _fix_commit(tmp_path)
    _forge_receipt(conn, intent_id, judge_source="bootstrap")
    try:
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "bootstrap receipt after the H1a-2 cutoff" in " ".join(result.violations)


def test_merge_check_runs_through_the_trusted_launcher(tmp_path: Path, launcher_home: Path) -> None:
    repo, conn, _intent_id = _fix_commit(tmp_path)
    installed = launcher_home / judge_launcher.LAUNCHER_NAME
    installed.write_bytes(installed.read_bytes() + b"\n# tampered\n")
    try:
        tampered = intent.merge_check(conn, repo=repo, base="main")
        installed.unlink()
        missing = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert tampered.allowed is False
    assert "launcher hash mismatch" in tampered.reason
    assert missing.allowed is False
    assert "not installed" in missing.reason


def test_merge_check_through_the_launcher_rejects_a_base_that_is_not_main(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, _intent_id = _fix_commit(tmp_path)
    try:
        result = intent.merge_check(conn, repo=repo, base="HEAD")
    finally:
        conn.close()
    assert result.allowed is False
    assert "tip of main" in result.reason


def _receipt_case(tmp_path: Path) -> tuple[Path, sqlite3.Connection, str, str, dict[str, object]]:
    """Real repo + DB + fix intent, and a receipt that meets every condition for `base`."""
    repo, base = _build_repo(tmp_path)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    good: dict[str, object] = {
        "judge_source": "base",
        "judge_hash": _git(repo, "rev-parse", f"{base}:src/c5t"),
        "staged_tree_sha": _git(repo, "rev-parse", f"{base}^{{tree}}"),
    }
    return repo, conn, _open_fix(conn), base, good


def _insert_receipt(conn: sqlite3.Connection, intent_id: str, detail: str) -> None:
    with db.transaction(conn):
        conn.execute(
            "INSERT INTO change_intent_events(intent_id, ts, action, detail)"
            " VALUES (?, ?, 'verified', ?)",
            (intent_id, db.utc_now(), detail),
        )


def _receipt_violation(
    tmp_path: Path,
    detail: str | None = None,
    *,
    changes: dict[str, object] | None = None,
    receipt_base: str = "",
    main: str = "",
    commit: str = "",
) -> str | None:
    repo, conn, intent_id, base, good = _receipt_case(tmp_path)
    try:
        if detail is None:
            detail = json.dumps({**good, **(changes or {})})
        if detail:
            _insert_receipt(conn, intent_id, detail)
        return intent._merge_receipt_violation(
            conn, repo, commit or base, intent_id, receipt_base or base, main or base
        )
    finally:
        conn.close()


def test_receipt_happy_path_has_no_violation(tmp_path: Path) -> None:
    assert _receipt_violation(tmp_path) is None


@pytest.mark.parametrize("detail", ["", "not json", "[]"])
def test_receipt_missing_or_not_an_object(tmp_path: Path, detail: str) -> None:
    assert "verified receipt missing" in str(_receipt_violation(tmp_path, detail))


def test_receipt_bootstrap_after_cutoff_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, changes={"judge_source": "bootstrap"})
    assert "bootstrap receipt after the H1a-2 cutoff" in str(violation)


def test_receipt_bootstrap_allowed_before_cutoff_still_needs_the_base_judge(
    tmp_path: Path,
) -> None:
    """The real repo holds the cutoff commit; a base at the cutoff is bootstrap-allowed."""
    root = Path(intent.__file__).resolve().parent.parent
    cutoff = intent.JUDGE_CUTOFF_SHA
    assert intent._bootstrap_allowed(root, cutoff)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        intent_id = _open_fix(conn)
        _insert_receipt(conn, intent_id, json.dumps({"judge_source": "bootstrap"}))
        violation = intent._merge_receipt_violation(conn, root, cutoff, intent_id, cutoff, cutoff)
    finally:
        conn.close()
    assert "receipt was not issued by the base judge" in str(violation)
    assert "after the H1a-2 cutoff" not in str(violation)


def test_receipt_source_not_base_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, changes={"judge_source": "branch"})
    assert "receipt was not issued by the base judge" in str(violation)


def test_receipt_base_judge_hash_unresolvable_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, receipt_base="0" * 40, main="0" * 40)
    assert "receipt was not issued by the base judge" in str(violation)


def test_receipt_judge_hash_mismatch_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, changes={"judge_hash": "0" * 40})
    assert "receipt judge_hash differs from the base judge" in str(violation)


def test_receipt_base_not_main_tip_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, main="f" * 40)
    assert "rebase and verify again" in str(violation)


def test_receipt_commit_tree_unresolvable_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, commit="0" * 40)
    assert "commit tree differs from receipt staged_tree_sha" in str(violation)


def test_receipt_staged_tree_mismatch_fails(tmp_path: Path) -> None:
    violation = _receipt_violation(tmp_path, changes={"staged_tree_sha": "0" * 40})
    assert "commit tree differs from receipt staged_tree_sha" in str(violation)


def test_judge_merge_check_in_process_allows_and_denies(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, conn, intent_id = _fix_commit(tmp_path)
    request: dict[str, object] = {
        "repo": str(repo),
        "db": str(tmp_path / "c5t.db"),
        "base": "main",
        "legacy_before": None,
    }
    try:
        allowed = intent.judge_merge_check(request)
        _forge_receipt(conn, intent_id, judge_hash="0" * 40)
        denied = intent.judge_merge_check(request)
    finally:
        conn.close()
    assert allowed["allowed"] is True, allowed
    assert denied["allowed"] is False
    assert "judge_hash differs" in " ".join(str(item) for item in denied["violations"])


def test_judge_merge_check_bad_request_fails_closed() -> None:
    result = intent.judge_merge_check({})
    assert result["allowed"] is False
    assert "merge judge failed" in str(result["reason"])


def test_merge_check_via_launcher_needs_a_database_path(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, _base = _build_repo(tmp_path)
    memory = sqlite3.connect(":memory:")
    try:
        result = intent._merge_check_via_launcher(memory, repo, "main", None)
    finally:
        memory.close()
    assert (result.allowed, result.reason) == (False, "database path unavailable")


def test_launcher_main_rejects_bad_requests() -> None:
    for raw, reason in (("{", "judge_failed"), ('{"protocol": 99}', "invalid_protocol")):
        out = io.StringIO()
        assert judge_launcher.main(io.StringIO(raw), out) == 0
        response = json.loads(out.getvalue())
        assert (response["status"], response["reason"]) == ("invalid", reason)


def test_install_command_copies_the_versioned_launcher(tmp_path: Path) -> None:
    source = Path(judge_launcher.__file__)
    run_tool(
        [sys.executable, "-I", str(source), "install", str(tmp_path / "home")],
        check=True,
        capture_output=True,
    )
    copied = tmp_path / "home" / judge_launcher.LAUNCHER_NAME
    assert copied.read_bytes() == source.read_bytes()
