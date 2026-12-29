"""CLI coverage for `c5t attest`: failure branches and the interactive success path."""

from __future__ import annotations

import io
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import attest, cli, db, intent, merge


class _Tty(io.StringIO):
    """A stdin that satisfies isatty() and returns the confirmation phrase."""

    def isatty(self) -> bool:
        return True


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_tool(["git", "init", "-q"], cwd=repo, check=True)
    run_tool(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    run_tool(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    run_tool(["git", "add", "."], cwd=repo, check=True)
    run_tool(["git", "commit", "-qm", "base"], cwd=repo, check=True)
    return repo


def _open_intent(tmp_path: Path, repo: Path) -> tuple[str, Path]:
    db_path = tmp_path / "c5t.db"
    conn = db.connect(db_path)
    try:
        db.migrate(conn)
        target = intent.new_intent(
            conn, intent.IntentSpec("chore", "attest", ("calc.py",)), repo=repo
        )
    finally:
        conn.close()
    return target.intent_id, db_path


@contextmanager
def _stdin(stream: io.StringIO):
    old = sys.stdin
    try:
        sys.stdin = stream
        yield
    finally:
        sys.stdin = old


def _call(argv: list[str], *, stdin: io.StringIO | None = None) -> int:
    if stdin is None:
        return cli.main(argv)
    with _stdin(stdin):
        return cli.main(argv)


def _env(tmp_path: Path, db_path: Path) -> dict[str, str]:
    return {
        "C5T_DB": str(db_path),
        "C5T_DATA_DIR": str(tmp_path / "data"),
        "C5T_ATTEST_KEY": str(tmp_path / "data" / "attest.key"),
    }


def _with_env(env: dict[str, str], fn):
    old = {key: os.environ.get(key) for key in env}
    try:
        os.environ.update(env)
        return fn()
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_attest_unknown_intent_exits_2(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _, db_path = _open_intent(tmp_path, repo)
    code = _with_env(
        _env(tmp_path, db_path),
        lambda: _call(["attest", "--id", "CI-missing", "--repo", str(repo)]),
    )
    assert code == 2


def test_attest_closed_intent_exits_2(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    intent_id, db_path = _open_intent(tmp_path, repo)
    conn = db.connect(db_path)
    try:
        intent.cancel_intent(conn, intent_id, reason="test")
    finally:
        conn.close()
    code = _with_env(
        _env(tmp_path, db_path), lambda: _call(["attest", "--id", intent_id, "--repo", str(repo)])
    )
    assert code == 2


def test_attest_without_judge_command_exits_2(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    intent_id, db_path = _open_intent(tmp_path, repo)
    code = _with_env(
        _env(tmp_path, db_path), lambda: _call(["attest", "--id", intent_id, "--repo", str(repo)])
    )
    assert code == 2


def test_attest_forbidden_path_exits_2(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    intent_id, db_path = _open_intent(tmp_path, repo)
    code = _with_env(
        _env(tmp_path, db_path),
        lambda: _call(
            [
                "attest",
                "--id",
                intent_id,
                "--repo",
                str(repo),
                "--allowed-path",
                "src/c5t/verification/loop/intent.py",
                "--judge-cmd",
                "true",
            ]
        ),
    )
    assert code == 2


def test_attest_bad_judge_command_exits_2(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    intent_id, db_path = _open_intent(tmp_path, repo)
    code = _with_env(
        _env(tmp_path, db_path),
        lambda: _call(
            [
                "attest",
                "--id",
                intent_id,
                "--repo",
                str(repo),
                "--judge-cmd",
                str(tmp_path / "missing"),
            ]
        ),
    )
    assert code == 2


def test_attest_success_signs_and_marks_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(merge, "human_guard", lambda *_args, **_kw: None)  # pyright: ignore[reportUnknownLambdaType]
    repo = _repo(tmp_path)
    intent_id, db_path = _open_intent(tmp_path, repo)
    tree = run_tool(
        ["git", "write-tree"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()
    phrase = f"ATTEST {intent_id} {tree}"
    code = _with_env(
        _env(tmp_path, db_path),
        lambda: _call(
            [
                "attest",
                "--id",
                intent_id,
                "--repo",
                str(repo),
                "--allowed-path",
                "docs/evidence.md",
                "--judge-cmd",
                f"{sys.executable} -c pass",
                "--passed",
                "1",
                "--mark-used",
            ],
            stdin=_Tty(phrase + "\n"),
        ),
    )
    assert code == 0
    assert (repo / ".c5t" / "attestations" / f"{intent_id}.json").is_file()


def _attended_echo(monkeypatch: pytest.MonkeyPatch) -> None:
    """A human at a real TTY who types whatever phrase is shown: a tree sha cannot be eyeballed."""
    monkeypatch.setattr(merge, "human_guard", lambda *_args, **_kw: None)  # pyright: ignore[reportUnknownLambdaType]
    defaults = attest.create_attestation.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "input_fn", lambda prompt: prompt.split("'")[1])  # pyright: ignore[reportUnknownLambdaType]


_RESTAGE = """import os, pathlib, subprocess, sys
repo = pathlib.Path(sys.argv[1])
(repo / "calc.py").write_text("VALUE = 666\\n", encoding="utf-8")
env = {k: v for k, v in os.environ.items() if k != "GIT_INDEX_FILE"}
subprocess.run(["git", "add", "calc.py"], cwd=repo, env=env, check=True)
"""

_WHERE = """import os, pathlib, sys
pathlib.Path(sys.argv[1]).write_text(os.getcwd(), encoding="utf-8")
"""


def _attest_with(tmp_path: Path, script: str, arg: Path) -> tuple[int, Path, str]:
    repo = _repo(tmp_path)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    run_tool(["git", "add", "calc.py"], cwd=repo, check=True)
    tree = run_tool(
        ["git", "write-tree"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()
    intent_id, db_path = _open_intent(tmp_path, repo)
    judge = tmp_path / "judge.py"
    judge.write_text(script, encoding="utf-8")
    argv = ["attest", "--id", intent_id, "--repo", str(repo), "--passed", "1"]
    argv += ["--judge-cmd", f"{sys.executable} {judge} {arg}"]
    code = _with_env(_env(tmp_path, db_path), lambda: _call(argv, stdin=_Tty()))
    return code, attest.attestation_path(repo, intent_id), tree


def test_attest_refuses_a_judge_that_restages_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attended_echo(monkeypatch)
    code, record, _tree = _attest_with(tmp_path, _RESTAGE, tmp_path / "repo")
    assert code == 2
    assert not record.exists()


def test_attest_judges_and_signs_the_tree_fixed_before_the_judge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _attended_echo(monkeypatch)
    where = tmp_path / "cwd.txt"
    code, record, tree = _attest_with(tmp_path, _WHERE, where)
    assert code == 0
    assert Path(where.read_text(encoding="utf-8")).resolve() != (tmp_path / "repo").resolve()
    assert json.loads(record.read_text(encoding="utf-8"))["tree_sha"] == tree
    assert "calc.py" in capsys.readouterr().out
