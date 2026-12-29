"""D1: the judge comes from the base and its surface cannot be edited by the branch.

Each test builds a real git repo with the real ``c5t`` package committed at the base,
so verification goes through the pinned launcher and the base worktree, not through a stub.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from collections.abc import Generator
from pathlib import Path
from typing import cast

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, judge_launcher

FIX_TEST = "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n"
# A judge that answers "verified" no matter what: exactly what a hostile branch would add.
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
PASSING_CONFTEST = (
    "import pytest\n\n\n"
    "def pytest_collection_modifyitems(items):\n"
    "    for item in items:\n"
    "        item.add_marker(pytest.mark.skip(reason='forced pass'))\n"
)


def _git(repo: Path, *args: str) -> str:
    result = run_tool(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, timeout=120
    )
    return result.stdout.strip()


@copy_cached
def _build_repo(root: Path, *, test_body: str | None = None) -> tuple[Path, str]:
    """A main commit where the test is RED (calc.VALUE == 0), which is what red-first needs."""
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "checkout", "-q", "-b", "main")
    (root / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    shutil.copytree(
        Path(intent.__file__).parents[2],
        root / "src/c5t",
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
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(test_body or FIX_TEST, encoding="utf-8")
    (root / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "base")
    base = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "-b", "feature")
    return root, base


def _commit_on_main(repo: Path, message: str) -> str:
    """Commit on main and fast-forward the feature branch, so the new commit is the base."""
    _git(repo, "checkout", "-q", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "--ff-only", "main")
    return base


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _tests_command(path: str = "tests/test_calc.py") -> str:
    return f'"{sys.executable}" -m pytest {path} -q'


def _open_fix(
    conn: sqlite3.Connection,
    *,
    scope: tuple[str, ...] = ("calc.py",),
    tests: str | None = None,
    replace: bool = False,
) -> str:
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="D1 judge surface",
            scope=scope,
            hypothesis="VALUE starts at 0",
            evidence="calc.py:1",
            tests=(tests or _tests_command(),),
        ),
        replace=replace,
        replace_reason="second run of the same case" if replace else None,
    )
    return created.intent_id


def _event(conn: sqlite3.Connection, intent_id: str, action: str) -> dict[str, object]:
    row = conn.execute(
        "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?"
        " ORDER BY event_id DESC LIMIT 1",
        (intent_id, action),
    ).fetchone()
    assert row is not None, f"no {action} event for {intent_id}"
    parsed = json.loads(str(row[0]))
    assert isinstance(parsed, dict)
    return cast(dict[str, object], parsed)


def _actions(conn: sqlite3.Connection, intent_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT action FROM change_intent_events WHERE intent_id = ? ORDER BY event_id",
        (intent_id,),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _status(conn: sqlite3.Connection, intent_id: str) -> str:
    return intent.get_intent(conn, intent_id).status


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


def _verify(
    tmp_path: Path, repo: Path, base: str, *, scope: tuple[str, ...] = ("calc.py",)
) -> tuple[intent.VerifyResult, str, list[str]]:
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        intent_id = _open_fix(conn, scope=scope)
        result = intent.verify_intent(conn, intent_id, repo=repo, base=base)
        return result, _status(conn, intent_id), _actions(conn, intent_id)
    finally:
        conn.close()


def _worktrees(repo: Path) -> int:
    return _git(repo, "worktree", "list", "--porcelain").count("worktree ")


def _db_fix(tmp_path: Path, base_sha: str = "") -> str:
    conn = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(conn)
        intent_id = _open_fix(conn)
        with db.transaction(conn):
            conn.execute(
                "UPDATE change_intents SET base_sha = ? WHERE intent_id = ?",
                (base_sha, intent_id),
            )
        return intent_id
    finally:
        conn.close()


# --- T1: a judge edited to always PASS cannot turn a broken test into a PASS -------------


def test_t1_branch_judge_that_always_passes_fails_and_is_flagged(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    source = repo / "src/c5t/verification/loop" / "intent.py"
    source.write_text(source.read_text(encoding="utf-8") + FORGED_JUDGE, encoding="utf-8")
    # The test never passes: the fix is not made, only the judge is adulterated.
    _git(repo, "add", "src/c5t/verification/loop/intent.py")

    result, status, actions = _verify(
        tmp_path, repo, base, scope=("calc.py", "src/c5t/verification/loop/intent.py")
    )

    assert result.status == "failed", (result.status, result.detail, result.reason)
    assert "still fails" in result.detail
    assert status == "failed"
    assert "verify_indeterminate" not in actions
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "failed")
    finally:
        conn.close()
    assert event["judge_surface_changed"] is True
    assert "src/c5t/verification/loop/intent.py" in cast(list[object], event["surface_paths"])


def test_t1_forged_judge_with_a_green_test_is_indeterminate_not_verified(
    tmp_path: Path, launcher_home: Path
) -> None:
    """Even with a real fix, a branch judge edit is never PASS: the base bytes decide."""
    repo, base = _build_repo(tmp_path / "repo")
    source = repo / "src/c5t/verification/loop" / "intent.py"
    source.write_text(source.read_text(encoding="utf-8") + FORGED_JUDGE, encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "src/c5t/verification/loop/intent.py", "calc.py")

    result, status, _seen = _verify(
        tmp_path, repo, base, scope=("calc.py", "src/c5t/verification/loop/intent.py")
    )

    assert result.status == "indeterminate"
    assert result.reason == "judge_surface_changed"
    assert status == "open"


# --- T2: a fix outside the surface still proves red->green -------------------------------


def test_t2_fix_outside_the_surface_verifies(tmp_path: Path, launcher_home: Path) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    # A new test (common test file, copied to the base) that is red there and green in S.
    (repo / "tests" / "test_calc.py").write_text(
        FIX_TEST + "\n\ndef test_new_value():\n    assert calc.VALUE == 1\n", encoding="utf-8"
    )
    _git(repo, "add", "tests/test_calc.py")
    _commit(repo, "new red test")
    # The fix itself: outside the judge surface.
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")

    result, status, actions = _verify(tmp_path, repo, base, scope=("calc.py", "tests/test_calc.py"))

    assert result.status == "verified", (result.status, result.detail, result.reason)
    assert status == "verified"
    assert "verified" in actions
    assert result.base_returncode == 1
    assert result.current_returncode == 0


# --- T3: a fix that touches the surface is judged by the base and flagged ----------------


def test_t3_fix_that_touches_the_surface_is_indeterminate_and_open(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    # A real fix, plus a change inside the judge surface.
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "src/c5t/verification/loop" / "verifier.py").write_text(
        (repo / "src/c5t/verification/loop" / "verifier.py").read_text(encoding="utf-8")
        + "\n# tweak\n",
        encoding="utf-8",
    )
    _git(repo, "add", "calc.py", "src/c5t/verification/loop/verifier.py")

    result, status, actions = _verify(
        tmp_path, repo, base, scope=("calc.py", "src/c5t/verification/loop/verifier.py")
    )

    assert result.status == "indeterminate", (result.status, result.detail, result.reason)
    assert result.reason == "judge_surface_changed"
    assert status == "open"
    assert actions[-1] == "verify_indeterminate"
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "verify_indeterminate")
        stored = intent.get_intent(conn, result.intent_id)
    finally:
        conn.close()
    assert event["reason"] == "judge_surface_changed"
    assert event["judge_surface_changed"] is True
    detalhes = cast(dict[str, object], event["detalhes"])
    assert "src/c5t/verification/loop/verifier.py" in cast(list[object], detalhes["surface_paths"])
    assert stored.base_sha == ""
    assert stored.scope_sha == ""


def test_t3_surface_change_next_to_a_broken_test_is_never_a_pass(
    tmp_path: Path, launcher_home: Path
) -> None:
    """A genuinely failing test next to a surface edit is FAIL (never PASS), and flagged."""
    repo, base = _build_repo(tmp_path / "repo")
    (repo / "src/c5t/verification/loop" / "judge_entry.py").write_text(
        (repo / "src/c5t/verification/loop" / "judge_entry.py").read_text(encoding="utf-8")
        + "\n# tweak\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/c5t/verification/loop/judge_entry.py")

    result, status, actions = _verify(
        tmp_path, repo, base, scope=("calc.py", "src/c5t/verification/loop/judge_entry.py")
    )

    assert result.status == "failed"
    assert "still fails" in result.detail
    assert status == "failed"
    assert "verify_indeterminate" not in actions
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "failed")
    finally:
        conn.close()
    assert event["judge_surface_changed"] is True
    assert "src/c5t/verification/loop/judge_entry.py" in cast(list[object], event["surface_paths"])


# --- T4: a conftest that forces PASS -----------------------------------------------------


def test_t4_branch_conftest_that_forces_pass_is_flagged_and_open(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    # The branch "fixes" nothing and instead skips everything from tests/conftest.py.
    (repo / "tests" / "conftest.py").write_text(PASSING_CONFTEST, encoding="utf-8")
    _git(repo, "add", "tests/conftest.py")

    result, status, actions = _verify(tmp_path, repo, base, scope=("calc.py", "tests/conftest.py"))

    assert result.status == "indeterminate", (result.status, result.detail, result.reason)
    assert result.reason == "judge_surface_changed"
    assert status == "open"
    assert actions[-1] == "verify_indeterminate"
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "verify_indeterminate")
    finally:
        conn.close()
    detalhes = cast(dict[str, object], event["detalhes"])
    assert "tests/conftest.py" in cast(list[object], detalhes["surface_paths"])


def test_t4_modified_conftest_in_scope_is_surface_not_a_weakened_test(
    tmp_path: Path, launcher_home: Path
) -> None:
    """A conftest edit is D1's surface flag, never `existing_test_modified` and never PASS."""
    repo, _base = _build_repo(tmp_path / "repo")
    (repo / "tests" / "conftest.py").write_text("x = 1\n", encoding="utf-8")
    base = _commit_on_main(repo, "add a conftest")
    (repo / "tests" / "conftest.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "tests/conftest.py")

    result, status, _seen = _verify(tmp_path, repo, base, scope=("tests/conftest.py",))

    # `existing_test_modified` is the old verdict for a conftest edit; D1 owns it now.
    # The test is still genuinely red, so this is FAIL with the surface flag -- not
    # INDETERMINATE, which is reserved for harness-shaped failures (T1/T3).
    assert result.reason != "existing_test_modified"
    assert result.status == "failed", (result.status, result.detail, result.reason)
    assert "still fails" in result.detail
    assert status == "failed"
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "failed")
    finally:
        conn.close()
    assert event["judge_surface_changed"] is True
    assert "tests/conftest.py" in cast(list[object], event["surface_paths"])


# --- T5: the launcher materializes from git objects only ---------------------------------


def test_t5_launcher_judges_the_commit_not_the_dirty_base_worktree(
    tmp_path: Path, launcher_home: Path
) -> None:
    """A dirty file in the base working tree cannot change the verdict (git objects only)."""
    repo, base = _build_repo(tmp_path / "repo")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    dirty = "VALUE = 999\n"
    (repo / "calc.py").write_text(dirty, encoding="utf-8")

    work = tmp_path / "work dir with space"
    work.mkdir()
    response = judge_launcher.launch(
        {
            "protocol": 1,
            "repo": str(repo),
            "intent_id": _db_fix(tmp_path, base),
            "base_sha": base,
            "db": str(tmp_path / "c5t.db"),
        },
        python=sys.executable,
        workdir=work,
    )

    assert response["status"] == "verified", response
    assert list(work.iterdir()) == []
    assert _worktrees(repo) == 1
    assert (repo / "calc.py").read_text(encoding="utf-8") == dirty


def test_t5_launcher_cleans_up_after_an_exception_in_a_path_with_space(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    work = tmp_path / "work dir with space"
    work.mkdir()
    request: dict[str, object] = {
        "protocol": 1,
        "repo": str(repo),
        "intent_id": _db_fix(tmp_path, base),
        "base_sha": base,
        "db": str(tmp_path / "c5t.db"),
    }
    with pytest.raises(OSError):
        judge_launcher.launch(request, python=str(tmp_path / "no-such-python"), workdir=work)

    assert list(work.iterdir()) == []
    assert _worktrees(repo) == 1


# --- T6: the same S and base produce the same verdict twice ------------------------------


def _surface_case(root: Path) -> tuple[Path, str]:
    """The base is red; S fixes calc.py and also edits the verifier (judge surface)."""
    repo, base = _build_repo(root / "repo")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "src/c5t/verification/loop" / "verifier.py").write_text(
        (repo / "src/c5t/verification/loop" / "verifier.py").read_text(encoding="utf-8")
        + "\n# tweak\n",
        encoding="utf-8",
    )
    _git(repo, "add", "calc.py", "src/c5t/verification/loop/verifier.py")
    return repo, base


def test_t6_same_branch_and_base_give_the_same_indeterminate_twice(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _surface_case(tmp_path)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        verdicts = []
        for _ in range(2):
            intent_id = _open_fix(
                conn, scope=("calc.py", "src/c5t/verification/loop/verifier.py"), replace=True
            )
            verdicts.append(intent.verify_intent(conn, intent_id, repo=repo, base=base))
    finally:
        conn.close()
    assert [(item.status, item.reason) for item in verdicts] == [
        ("indeterminate", "judge_surface_changed"),
        ("indeterminate", "judge_surface_changed"),
    ]


def test_t6_same_branch_and_base_give_the_same_green_verdict_twice(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        verdicts = []
        for _ in range(2):
            intent_id = _open_fix(conn)
            verdicts.append(intent.verify_intent(conn, intent_id, repo=repo, base=base))
    finally:
        conn.close()
    assert [(item.status, item.base_returncode, item.current_returncode) for item in verdicts] == [
        ("verified", 1, 0),
        ("verified", 1, 0),
    ]


# --- the conftest hole: S's conftest is never copied into the base -----------------------


def test_branch_conftest_is_not_copied_into_the_base_and_cannot_create_a_pass(
    tmp_path: Path, launcher_home: Path
) -> None:
    """Without S's conftest the base cannot collect, and that is INDETERMINATE, not PASS."""
    repo, base = _build_repo(tmp_path / "repo")
    # S adds both the conftest its test needs and a new test; the base only gets the test.
    (repo / "tests" / "conftest.py").write_text(
        "import pytest\n\n\n@pytest.fixture\ndef value():\n    return 1\n", encoding="utf-8"
    )
    (repo / "tests" / "test_extra.py").write_text(
        "def test_needs_fixture(value):\n    assert value == 1\n", encoding="utf-8"
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "tests/conftest.py", "tests/test_extra.py")

    result, status, actions = _verify(
        tmp_path, repo, base, scope=("calc.py", "tests/conftest.py", "tests/test_extra.py")
    )

    assert result.status != "verified"
    assert status == "open"
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "verify_indeterminate")
    finally:
        conn.close()
    assert result.reason == "judge_surface_changed"
    assert event["judge_surface_changed"] is True
    detalhes = cast(dict[str, object], event["detalhes"])
    assert "tests/conftest.py" in cast(list[object], detalhes["surface_paths"])
    assert actions[-1] == "verify_indeterminate"


def test_prepare_base_tests_returns_skipped_surface_and_copies_common_tests(
    tmp_path: Path,
) -> None:
    repo, _base = _build_repo(tmp_path / "repo")
    (repo / "tests" / "conftest.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "tests" / "test_extra.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    base = _commit_on_main(repo, "conftest and a common test")
    (repo / "tests" / "conftest.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "tests" / "test_extra.py").write_text(
        "def test_ok():\n    assert True\n\n\ndef test_more():\n    assert True\n", encoding="utf-8"
    )
    _git(repo, "add", "tests/conftest.py", "tests/test_extra.py")

    worktree = tmp_path / "base-wt"
    _git(repo, "worktree", "add", "--detach", str(worktree), base)
    try:
        skipped = intent._prepare_base_tests(repo, worktree, base)
        copied = (worktree / "tests" / "test_extra.py").read_text(encoding="utf-8")
        conftest = worktree / "tests" / "conftest.py"
        conftest_exists = conftest.is_file()
        conftest_text = conftest.read_text(encoding="utf-8") if conftest_exists else ""
    finally:
        _git(repo, "worktree", "remove", "--force", str(worktree))

    assert skipped == ("tests/conftest.py",)
    assert "test_more" in copied
    # The base already had a conftest; S's version is not copied, the base bytes stay.
    assert conftest_exists is True
    assert conftest_text == "x = 1\n"


# --- base without the probe is INDETERMINATE, never S's probe ----------------------------


def test_base_probe_missing_is_indeterminate_and_open(tmp_path: Path, launcher_home: Path) -> None:
    repo, base = _build_repo(tmp_path / "repo")
    # The BASE itself has no probe (cut before the probe existed), the branch still does.
    _git(repo, "checkout", "-q", "-b", "no-probe", base)
    _git(repo, "rm", "-q", "src/c5t/verification/loop/pytest_probe.py")
    _git(repo, "commit", "-q", "-m", "base without probe")
    base_without_probe = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--ff-only", "no-probe")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "--ff-only", "main")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")

    result, status, actions = _verify(tmp_path, repo, base_without_probe, scope=("calc.py",))

    assert result.status == "indeterminate", (result.status, result.detail, result.reason)
    assert result.reason == "base_probe_missing"
    assert status == "open"
    assert actions[-1] == "verify_indeterminate"
    conn = db.connect(tmp_path / "c5t.db")
    try:
        event = _event(conn, result.intent_id, "verify_indeterminate")
    finally:
        conn.close()
    assert event["reason"] == "base_probe_missing"
    assert event["judge_surface_changed"] is False


def test_base_probe_source_raises_instead_of_using_the_branch_probe(tmp_path: Path) -> None:
    repo, _base = _build_repo(tmp_path / "repo")
    _git(repo, "rm", "-q", "src/c5t/verification/loop/pytest_probe.py")
    _git(repo, "commit", "-q", "-m", "no probe")
    without_probe = _git(repo, "rev-parse", "HEAD")
    assert (repo / "src/c5t/verification/loop" / "pytest_probe.py").exists() is False

    with (
        pytest.raises(intent.BaseProbeMissing) as raised,
        intent._base_probe_source(repo, without_probe),
    ):
        pytest.fail("the branch probe must never be yielded for a base without a probe")
    assert raised.value.REASON == "base_probe_missing"


def test_indeterminate_keeps_the_intent_open_and_unmergeable(
    tmp_path: Path, launcher_home: Path
) -> None:
    repo, base = _surface_case(tmp_path)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        intent_id = _open_fix(conn, scope=("calc.py", "src/c5t/verification/loop/verifier.py"))
        result = intent.verify_intent(conn, intent_id, repo=repo, base=base)
        stored = intent.get_intent(conn, intent_id)
        found = conn.execute(
            "SELECT COUNT(*) FROM change_intents WHERE intent_id = ? AND status = 'open'",
            (intent_id,),
        ).fetchone()
    finally:
        conn.close()
    assert result.status == "indeterminate"
    assert stored.status == "open"
    assert stored.base_sha == ""
    assert found is not None and int(found[0]) == 1


def test_judge_surface_covers_the_declared_paths() -> None:
    covered = {
        "src/c5t/verification/loop/intent.py": True,
        "src/c5t/verification/loop/judge_entry.py": True,
        "src/c5t/verification/loop/judge_launcher.py": True,
        "src/c5t/verification/loop/pytest_probe.py": True,
        "src/c5t/verification/loop/gate.py": True,
        "src/c5t/verification/loop/verifier.py": True,
        "src/c5t/verification/loop/verifiers/metric.py": True,
        "conftest.py": True,
        "tests/conftest.py": True,
        "tests/unit/conftest.py": True,
        "pyproject.toml": True,
        "pytest.ini": True,
        "setup.cfg": True,
        "tox.ini": True,
        "calc.py": False,
        "tests/test_calc.py": False,
        "src/c5t/verification/loop/models.py": False,
    }
    assert {path: intent._is_judge_surface(path) for path in covered} == covered


def test_local_plugin_paths_find_a_declared_plugin(tmp_path: Path) -> None:
    repo, _base = _build_repo(tmp_path / "repo")
    plugin = repo / "tests" / "probe_plugin.py"
    plugin.write_text("VALUE = 1\n", encoding="utf-8")

    paths = intent._local_plugin_paths(("pytest -p probe_plugin tests/test_calc.py",), repo)

    assert paths == ("tests/probe_plugin.py",)
    assert intent._local_plugin_paths(("pytest -p no:xdist",), repo) == ()
