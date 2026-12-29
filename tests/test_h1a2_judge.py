"""Test h1a2 judge, including base judge runs red in base and green in staged tree."""

from __future__ import annotations

import io
import json
import shutil
import sys
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, judge_entry


def _git(repo: Path, *args: str) -> str:
    result = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "checkout", "-q", "-b", "main")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")


@copy_cached
def _build_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    _init_repo(repo)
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


def _event_detail(conn: object, intent_id: str, action: str | None = None) -> dict[str, object]:
    if action is None:
        row = conn.execute(
            "SELECT detail FROM change_intent_events WHERE intent_id = ?"
            " ORDER BY event_id DESC LIMIT 1",
            (intent_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?"
            " ORDER BY event_id DESC LIMIT 1",
            (intent_id, action),
        ).fetchone()
    assert row is not None
    parsed = json.loads(str(row[0]))
    assert isinstance(parsed, dict)
    return parsed


def test_base_judge_runs_red_in_base_and_green_in_staged_tree(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")

    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = intent.new_intent(
            conn,
            intent.IntentSpec(
                kind="fix",
                title="H1a-2 judge",
                scope=("calc.py",),
                hypothesis="base is red",
                evidence="calc.py:1",
                tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
            ),
        )
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
        detail = _event_detail(conn, created.intent_id, "verified")
    finally:
        conn.close()

    assert result.status == "verified"
    assert detail["judge_source"] == "base"
    assert detail["judge_hash"]
    assert detail["probe_blob"]
    assert detail["staged_tree_sha"]


def test_green_uses_the_index_not_the_dirty_worktree(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")

    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = intent.new_intent(
            conn,
            intent.IntentSpec(
                kind="fix",
                title="H1a-2 staged tree",
                scope=("calc.py",),
                hypothesis="base is red",
                evidence="calc.py:1",
                tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
            ),
        )
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
    finally:
        conn.close()

    assert result.status == "verified"


def test_judge_entry_rejects_unknown_protocol(tmp_path: Path) -> None:
    repo, _base = _build_repo(tmp_path)
    script = (
        "import sys;"
        f"sys.path.insert(0, {str(repo / 'src')!r});"
        "from c5t.verification.loop.judge_entry import main;"
        "raise SystemExit(main())"
    )
    completed = run_tool(
        [sys.executable, "-I", "-c", script],
        input='{"protocol": 99}',
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    response = json.loads(completed.stdout)
    assert response["status"] == "invalid"
    assert response["reason"] == "invalid_protocol"


def test_judge_verify_rejects_invalid_request() -> None:
    assert intent.judge_verify({"protocol": 99})["reason"] == "invalid_protocol"
    assert intent.judge_verify({"protocol": 1})["reason"] == "invalid_protocol"


def test_judge_verify_rejects_non_fix_intent(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = intent.new_intent(
            conn,
            intent.IntentSpec(
                kind="feature",
                title="not a fix",
                scope=("calc.py",),
                hypothesis="feature",
                evidence="calc.py:1",
                tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
            ),
        )
    finally:
        conn.close()
    response = intent.judge_verify(
        {
            "protocol": 1,
            "repo": str(repo),
            "intent_id": created.intent_id,
            "base_sha": base,
            "db": str(tmp_path / "c5t.db"),
        }
    )
    assert response["status"] == "invalid"
    assert response["reason"] == "judge_failed"


def test_judge_execute_covers_the_staged_path_directly(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    db_path = tmp_path / "c5t.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    try:
        created = intent.new_intent(
            conn,
            intent.IntentSpec(
                kind="fix",
                title="direct judge",
                scope=("calc.py",),
                hypothesis="base is red",
                evidence="calc.py:1",
                tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
            ),
        )
    finally:
        conn.close()
    result = intent._judge_execute(repo, created.intent_id, base, db_path)
    assert result.status == "verified"


def _new_fix(conn: object, scope: tuple[str, ...] = ("calc.py",)) -> object:
    return intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="h1a-2 guard",
            scope=scope,
            hypothesis="base is red",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )


def test_verify_rejects_existing_test_change_in_index(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    test_file = repo / "tests" / "test_calc.py"
    test_file.write_text(
        'import calc\nimport pytest\n\n@pytest.mark.skip(reason="weakened")\n'
        "def test_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "tests/test_calc.py")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _new_fix(conn, ("calc.py", "tests/test_calc.py"))
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
    finally:
        conn.close()
    assert result.status == "invalid"
    assert result.reason == "existing_test_modified"


def test_verify_rejects_staged_file_outside_scope(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "extra.txt").write_text("outside\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "extra.txt")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _new_fix(conn)
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
    finally:
        conn.close()
    assert result.status == "failed"
    assert "outside scope" in result.detail


def test_diff_changes_handles_renames_and_copies() -> None:
    changes = intent._diff_changes("R100\0old.py\0new.py\0C80\0src.py\0copy.py\0M\0a.py\0")
    assert changes == [
        ("R100", "new.py", "old.py"),
        ("C80", "copy.py", None),
        ("M", "a.py", None),
    ]


def test_untracked_test_changes_fails_closed_outside_git(tmp_path: Path) -> None:
    with pytest.raises(intent.IntentVerificationError):
        intent._untracked_test_changes(tmp_path)


def test_staged_outside_scope_fails_closed_outside_git(tmp_path: Path) -> None:
    with pytest.raises(intent.IntentVerificationError):
        intent._staged_outside_scope(tmp_path, "HEAD", ("calc.py",))


def test_judge_entry_main_in_process_invalid_json() -> None:
    out = io.StringIO()
    assert judge_entry.main(io.StringIO("{"), out) == 0
    response = json.loads(out.getvalue())
    assert response["status"] == "invalid"
    assert response["reason"] == "invalid_protocol"


def test_judge_entry_main_in_process_protocol() -> None:
    out = io.StringIO()
    assert judge_entry.main(io.StringIO('{"protocol": 99}'), out) == 0
    response = json.loads(out.getvalue())
    assert response["status"] == "invalid"
    assert response["reason"] == "invalid_protocol"


def test_base_judge_ignores_tampered_branch_judge(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    (repo / "src/c5t/verification/loop" / "judge_entry.py").write_text(
        "raise SystemExit(0)\n", encoding="utf-8"
    )
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _new_fix(conn)
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
        detail = _event_detail(conn, created.intent_id, "verify_indeterminate")
        verified = conn.execute(
            "SELECT 1 FROM change_intent_events WHERE intent_id = ? AND action = 'verified'",
            (created.intent_id,),
        ).fetchone()
        stored = intent.get_intent(conn, created.intent_id)
    finally:
        conn.close()
    assert result.status == "indeterminate"
    assert result.reason == "judge_surface_changed"
    assert detail["judge_surface_changed"] is True
    assert verified is None
    assert stored.status == "open"


def test_verify_cleans_temporary_worktrees(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _new_fix(conn)
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
    finally:
        conn.close()
    assert result.status == "verified"
    listed = run_tool(
        ["git", "worktree", "list", "--porcelain"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert listed.count("worktree ") == 1


def _build_package_omitted_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    _init_repo(repo)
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
        "from pathlib import Path\n\n\ndef test_value():\n"
        '    assert "VALUE = 1" in Path("calc.py").read_text()\n',
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def test_tampered_branch_judge_cannot_turn_invalid_into_verified(tmp_path: Path) -> None:
    repo, base = _build_package_omitted_repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    malicious = (
        "\n\ndef _judge_execute(*args: object, **kwargs: object) -> object:\n"
        "    return VerifyResult('fake', 'verified', 'fake')\n"
    )
    (repo / "src/c5t/verification/loop" / "intent.py").write_text(
        (repo / "src/c5t/verification/loop" / "intent.py").read_text(encoding="utf-8") + malicious,
        encoding="utf-8",
    )
    _git(repo, "add", "src/c5t/verification/loop/intent.py")
    expected_hash = _git(repo, "rev-parse", f"{base}:src/c5t")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _new_fix(conn, ("calc.py", "src/c5t/verification/loop/intent.py"))
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
        detail = _event_detail(conn, created.intent_id, "verify_indeterminate")
        verified = conn.execute(
            "SELECT 1 FROM change_intent_events WHERE intent_id = ? AND action = 'verified'",
            (created.intent_id,),
        ).fetchone()
        stored = intent.get_intent(conn, created.intent_id)
    finally:
        conn.close()
    assert result.status == "indeterminate"
    assert result.reason == "judge_surface_changed"
    assert detail["judge_surface_changed"] is True
    assert verified is None
    assert stored.status == "open"
    assert detail.get("judge_hash") != expected_hash


def test_base_test_changes_fails_on_bad_base(tmp_path: Path) -> None:
    repo, _base = _build_repo(tmp_path)
    with pytest.raises(intent.IntentVerificationError):
        intent._base_test_changes(repo, "0" * 40)


def test_apply_base_test_change_deletes_file(tmp_path: Path) -> None:
    base_wt = tmp_path / "base"
    base_wt.mkdir()
    target = base_wt / "tests" / "test_old.py"
    target.parent.mkdir()
    target.write_text("x\n", encoding="utf-8")
    intent._apply_base_test_change(tmp_path, base_wt, "D", "tests/test_old.py", None)
    assert not target.exists()


def test_index_test_violations_flag_conftest(tmp_path: Path) -> None:
    repo, base = _build_repo(tmp_path)
    (repo / "tests" / "conftest.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "tests/conftest.py")
    issues = intent._test_violations_index(repo, base)
    assert any(issue["kind"] == "conftest" for issue in issues)


def test_judge_entry_rejects_origin_outside_base() -> None:
    assert judge_entry._origin_ok(Path(intent.__file__).parent) is True
    assert judge_entry._origin_ok(Path(intent.__file__).parent.parent / "outside") is False


def test_judge_base_valid_rejects_branch_commit_without_intent_base(tmp_path: Path) -> None:
    repo, _base = _build_repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-q", "-m", "branch only")
    head = _git(repo, "rev-parse", "HEAD")
    conn = db.connect(tmp_path / "c5t.db")
    db.migrate(conn)
    try:
        created = _new_fix(conn)
        with pytest.raises(intent.IntentVerificationError, match="base_unverifiable"):
            intent._judge_base_valid(repo, created, head)
    finally:
        conn.close()


def test_judge_entry_rejects_shadowed_c5t(tmp_path: Path) -> None:
    repo, _base = _build_repo(tmp_path)
    fake = tmp_path / "fake_pkg" / "c5t/verification/loop"
    fake.mkdir(parents=True)
    real = Path(intent.__file__).parent
    shutil.copytree(real.parents[1] / "core", fake.parents[1] / "core")
    (fake / "verifiers").mkdir()
    shutil.copy(real / "verifiers/receipt.v2.json", fake / "verifiers")
    for name in ("__init__.py", "judge_entry.py"):
        shutil.copy(real / name, fake / name)
    (fake / "intent.py").write_text("", encoding="utf-8")
    script = (
        "import sys;"
        f"sys.path.insert(0, {str(fake.parents[2])!r});"
        "from c5t.verification.loop import judge_entry;"
        f"sys.argv = ['judge', {str(repo)!r}];"
        "raise SystemExit(judge_entry.main())"
    )
    completed = run_tool(
        [sys.executable, "-I", "-c", script],
        input='{"protocol": 1}',
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    response = json.loads(completed.stdout)
    assert response["status"] == "invalid"
    assert response["reason"] == "origin_outside_tree"
