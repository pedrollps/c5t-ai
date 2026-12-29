"""Test external judge, including happy path receipt and tree."""

import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import cast

from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import cli
from c5t.verification.loop.external_judge import judge_external, run_external_judge

ROOT = Path(__file__).resolve().parents[1]
PY = Path(sys.executable).as_posix()


def _git(repo: Path, *args: str) -> str:
    done = run_tool(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _fake_script() -> str:
    return """import json, os, pathlib, sys
arg = sys.argv[1] if len(sys.argv) > 1 else "ok"
if os.environ.get("C5T_SECRET"):
    raise SystemExit(9)
if arg == "test":
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    passed = 0 if "--skip" in sys.argv else count
    if "--noreport" not in sys.argv:
        report = pathlib.Path(".report/tests.json")
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(
            json.dumps({"numTotalTests": count, "numPassedTests": passed, "numFailedTests": 0}),
            encoding="utf-8",
        )
    raise SystemExit(0)
raise SystemExit(1 if "fail" in sys.argv else 0)
"""


@copy_cached
def _empty_repo(repo: Path) -> None:
    """An initialised repo on main with the test identity and no commits."""
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "test")
    _git(repo, "config", "user.email", "test@example.invalid")


@copy_cached
def _repo(
    tmp_path: Path,
    *,
    test_report: str = ".report/tests.json",
    test_argv: str = "test",
    check_argv: str = "ok",
    pre_report: bool = False,
    install_bad: bool = False,
) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    _empty_repo(repo)
    _write(repo / "tools/fake.py", _fake_script())
    if check_argv == "__cmd__":
        _write(repo / "tools/fake.cmd", f'@echo off\n"{PY}" "%~dp0fake.py" %*\n')
    _write(repo / "app.txt", "base")
    test_args = ", ".join(json.dumps(part) for part in test_argv.split())
    if check_argv == "__bad__":
        check = '["C:/no/such/c5t-tool.exe"]'
    elif check_argv == "__cmd__":
        check = '["tools/fake.cmd"]'
    else:
        check = f'["{PY}", "tools/fake.py", "{check_argv}"]'
    test_line = (
        '["pnpm", "test"]'
        if test_argv == "__alias__"
        else f'["{PY}", "tools/fake.py", {test_args}]'
    )
    install_line = 'install = ["pnpm", "install"]\n' if install_bad else ""
    config = f"""version = 1
timeout_s = 60
min_tests = 2
test_report = "{test_report}"
[commands]
{install_line}check = {check}
test = {test_line}
build = ["{PY}", "tools/fake.py", "ok"]
"""
    _write(repo / ".c5t/judge.toml", config)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "main")
    _git(repo, "switch", "-c", "feature")
    _write(repo / "app.txt", "feature")
    if pre_report:
        _write(
            repo / ".report/tests.json",
            '{"numTotalTests":999,"numPassedTests":999,"numFailedTests":0}',
        )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feature")
    return repo, _git(repo, "rev-parse", "HEAD")


def _deny(repo: Path, **kwargs: object) -> dict[str, object]:
    options: dict[str, object] = {"base": "main", "kind": "feature", **kwargs}
    result = judge_external(repo, **options)  # type: ignore[arg-type]
    assert result["allowed"] is False
    return result


def test_happy_path_receipt_and_tree(tmp_path: Path) -> None:
    repo, commit = _repo(tmp_path)
    result = run_external_judge(repo, commit=commit)
    receipt = cast(dict[str, object], result["receipt"])
    assert result["allowed"] is True
    assert receipt["target_sha"] == commit
    assert receipt["staged_tree_sha"] == _git(repo, "rev-parse", f"{commit}^{{tree}}")
    assert receipt["test_count"] == 2
    commands = cast(list[object], receipt["commands"])
    assert [cast(dict[str, object], c)["name"] for c in commands] == ["check", "test", "build"]


def test_branch_cannot_change_config(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    _write(
        repo / ".c5t/judge.toml",
        """version = 1
timeout_s = 60
min_tests = 1
test_report = ".report/tests.json"
[commands]
check = ["true"]
test = ["true"]
build = ["true"]
""",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "branch config")
    result = run_external_judge(repo, commit="HEAD")
    assert result["allowed"] is True
    receipt = cast(dict[str, object], result["receipt"])
    assert receipt["config_blob"] == _git(repo, "rev-parse", "main:.c5t/judge.toml")


def test_missing_report_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_argv="test 2 --noreport")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "tests_missing"


def test_zero_tests_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_argv="test 0")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "tests_vacuous"


def test_failing_check_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, check_argv="fail")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "command_failed"


def test_skipped_tests_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_argv="test 2 --skip")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "tests_vacuous"


def test_preexisting_report_is_removed(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_argv="test 2 --noreport", pre_report=True)
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "tests_missing"


def test_target_must_descend_from_main(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    _git(repo, "switch", "--orphan", "orphan")
    _write(repo / "orphan.txt", "orphan")
    _git(repo, "add", "orphan.txt")
    _git(repo, "commit", "-m", "orphan")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "base_unverifiable"


def test_env_is_stripped(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    os.environ["C5T_SECRET"] = "do-not-leak"  # noqa: S105 - public sentinel for environment stripping
    try:
        result = run_external_judge(repo, commit="HEAD")
    finally:
        os.environ.pop("C5T_SECRET", None)
    assert result["allowed"] is True


def test_cmd_tool_resolves(tmp_path: Path) -> None:
    if os.name != "nt":
        return
    repo, _ = _repo(tmp_path, check_argv="__cmd__")
    result = run_external_judge(repo, commit="HEAD")
    assert result["allowed"] is True


def test_lockfile_change_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    _write(repo / "pnpm-lock.yaml", "base")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "lock")
    _write(repo / "pnpm-lock.yaml", "changed")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "lock changed")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "lockfile_changed"


def test_base_must_be_main_tip(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    result = _deny(repo, base="HEAD", commit="HEAD")
    assert result["reason"] == "base_unverifiable"


def test_unsafe_report_path_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_report="../escape.json")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "config_invalid"


def test_missing_tool_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, check_argv="__bad__")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "tool_missing"


def test_cli_external_judge_json(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    stream = io.StringIO()
    with redirect_stdout(stream):
        rc = cli.main(["external-judge", "--repo", str(repo), "--commit", "HEAD", "--json"])
    out = stream.getvalue()
    assert rc == 0
    assert '"allowed": true' in out


def test_cli_external_judge_denied(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_argv="test 0")
    stream = io.StringIO()
    with redirect_stdout(stream):
        rc = cli.main(["external-judge", "--repo", str(repo), "--commit", "HEAD"])
    out = stream.getvalue()
    assert rc == 1
    assert "tests_vacuous" in out


def test_script_alias_rejected(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, test_argv="__alias__")
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "config_invalid"


def test_install_requires_safe_flags(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path, install_bad=True)
    result = _deny(repo, commit="HEAD")
    assert result["reason"] == "config_invalid"
