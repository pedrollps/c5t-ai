"""Test hooks fail closed, including check paths short circuits first denial."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, gate, intent, intent_cli
from c5t.verification.loop.cli import build_parser


@pytest.fixture
def conn(migrated_db: Path) -> sqlite3.Connection:
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _git(repo: Path, *args: str) -> None:
    run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _build_repo(tmp_path / "repo")


@copy_cached
def _build_repo(root: Path) -> Path:
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(
        "def test_value():\n    assert True\n", encoding="utf-8"
    )
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    return root


def _open_scope(conn: sqlite3.Connection, repo: Path) -> str:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    return intent.current_branch(repo)


def test_check_paths_short_circuits_first_denial(conn: sqlite3.Connection, repo: Path) -> None:
    branch = _open_scope(conn, repo)
    result = intent_cli._check_paths(  # pyright: ignore[reportPrivateUsage]
        conn, ["README.md", "calc.py"], repo, branch
    )
    assert result.allowed is False
    assert result.path.lower() == "readme.md"


def test_check_paths_allows_when_all_are_in_scope(conn: sqlite3.Connection, repo: Path) -> None:
    branch = _open_scope(conn, repo)
    result = intent_cli._check_paths(  # pyright: ignore[reportPrivateUsage]
        conn, ["calc.py", "calc.py"], repo, branch
    )
    assert result.allowed is True


def test_hook_rejects_edit_without_path(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn, {"tool_name": "Edit", "tool_input": {}}, repo=repo, host="claude"
    )
    assert result.allowed is False
    assert "without valid path" in result.reason


def test_hook_rejects_unknown_tool(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn,
        {"tool_name": "UnknownTool", "tool_input": {"file_path": "calc.py"}},
        repo=repo,
        host="claude",
    )
    assert result.allowed is False
    assert "unknown tool" in result.reason


def test_hook_allows_read_only_tool(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn,
        {"tool_name": "Read", "tool_input": {"file_path": "calc.py"}},
        repo=repo,
        host="claude",
    )
    assert result.allowed is True


def test_hook_opencode_write_payload(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    allowed = intent.check_hook_payload(
        conn, {"tool": "write", "args": {"filePath": "calc.py"}}, repo=repo, host="opencode"
    )
    denied = intent.check_hook_payload(
        conn,
        {"tool": "write", "args": {"filePath": "tests/test_calc.py"}},
        repo=repo,
        host="opencode",
    )
    assert allowed.allowed is True
    assert denied.allowed is False


def test_hook_opencode_raw_payload(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn,
        {"input": {"tool": "write"}, "output": {"args": {"filePath": "calc.py"}}},
        repo=repo,
        host="opencode",
    )
    assert result.allowed is True


def test_hook_extracts_notebook_path(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    allowed = intent.check_hook_payload(
        conn,
        {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "calc.py"}},
        repo=repo,
        host="claude",
    )
    denied = intent.check_hook_payload(
        conn,
        {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "tests/test_calc.py"}},
        repo=repo,
        host="claude",
    )
    assert allowed.allowed is True
    assert denied.allowed is False


def test_hook_patch_checks_every_path(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    patch = (
        "*** Begin Patch\n*** Update File: calc.py\n"
        "*** Move to: tests/test_calc.py\n*** End Patch\n"
    )
    result = intent.check_hook_payload(
        conn, {"tool_name": "apply_patch", "tool_input": {"patchText": patch}}, repo=repo
    )
    assert result.allowed is False


def test_hook_patch_without_paths_denies(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn, {"tool_name": "apply_patch", "tool_input": {"patchText": "not a patch"}}, repo=repo
    )
    assert result.allowed is False


def test_hook_rejects_unknown_host(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn,
        {"tool_name": "Edit", "tool_input": {"file_path": "calc.py"}},
        repo=repo,
        host="unknown",
    )
    assert result.allowed is False
    assert "unknown hook host" in result.reason


def test_hook_rejects_invalid_path_value(conn: sqlite3.Connection, repo: Path) -> None:
    intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=repo)
    result = intent.check_hook_payload(
        conn, {"tool_name": "Write", "tool_input": {"file_path": 42}}, repo=repo, host="claude"
    )
    assert result.allowed is False


# The OpenCode plugin scope test runs against the fixed bin now: tests/test_hook_bin.py.


def _shell(conn: sqlite3.Connection, repo: Path, tool: str, command: str, host: str) -> bool:
    result = intent.check_hook_payload(
        conn,
        {"tool_name": tool, "tool_input": {"command": command}},
        repo=repo,
        host=host,
    )
    return result.allowed


def test_shell_allowlist_allows_safe_commands(conn: sqlite3.Connection, repo: Path) -> None:
    for command in (
        "git status --short",
        "git diff --stat",
        "git add calc.py",
        "git commit -m change",
        "pytest -q",
        "python -m pytest -q",
        "ruff check .",
        "ruff format --check .",
        "c5t intent show --id CI-1",
        "c5t db status",
        "pyright c5t",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def test_shell_allowlist_rejects_unsafe_commands(conn: sqlite3.Connection, repo: Path) -> None:
    for command in (
        "git push origin main",
        "git -c core.hooksPath=x status",
        "git commit --no-verify -m change",
        "git diff --output=x",
        "c5t db migrate",
        "python -c 'print(1)'",
        "python script.py",
        "bash -c whoami",
        "echo hi",
        "ruff check --fix .",
        "ruff format .",
        "pytest; rm -rf .",
        "git status && rm -rf .",
        "python -m pip install x",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command


def test_shell_allowlist_hosts_and_payload_errors(conn: sqlite3.Connection, repo: Path) -> None:
    assert _shell(conn, repo, "bash", "git status", "opencode") is True
    assert _shell(conn, repo, "terminal", "git status", "hermes") is True
    assert _shell(conn, repo, "Bash", "git status", "opencode") is False
    assert _shell(conn, repo, "bash", "git status", "claude") is False
    missing = intent.check_hook_payload(
        conn, {"tool_name": "Bash", "tool_input": {}}, repo=repo, host="claude"
    )
    assert missing.allowed is False
    assert "without command" in missing.reason
    forbidden = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "tool_input": {"command": "git status\nrm -rf ."}},
        repo=repo,
        host="claude",
    )
    assert forbidden.allowed is False
    assert "forbidden metacharacters" in forbidden.reason


def test_shell_allowlist_targets_lote6_hardening(conn: sqlite3.Connection, repo: Path) -> None:
    for command in (
        "c5t intent replace --reason x",
        "c5t intent cancel --id CI-1",
        "c5t intent reopen --id CI-1 --reason x",
        "c5t intent new --replace --replace-reason x",
        "git commit -anm x",
        "git commit --no-veri -m x",
        "git diff --outp=f",
        "git diff --ext-dif",
        "git diff --no-index a b",
        "git add -f calc.py",
        "lizard -o out.txt .",
        "pytest --junitxml out.xml",
        "pyright --createstub c5t",
        "./git status",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    assert _shell(conn, repo, "Bash", "c5t intent check --path calc.py", "claude") is True
    assert _shell(conn, repo, "Bash", "git commit -m message", "claude") is True
    assert _shell(conn, repo, "Bash", "git commit -am message", "claude") is False
    assert _shell(conn, repo, "Bash", "git status", "claude") is True
    assert _shell(conn, repo, "Bash", "python -m c5t intent replace --reason x", "claude") is False
    evil = repo / "evil"
    evil.mkdir()
    (evil / "git").write_text("", encoding="utf-8")
    assert _shell(conn, repo, "Bash", "evil/git status", "claude") is False
    venv = repo / ".venv" / "Scripts"
    venv.mkdir(parents=True)
    (venv / "c5t.exe").write_text("", encoding="utf-8")
    assert _shell(conn, repo, "Bash", ".venv/Scripts/c5t.exe intent check", "claude") is True


def test_shell_allowlist_closes_lote7_review_findings(conn: sqlite3.Connection, repo: Path) -> None:
    for command in (
        "c5t intent new --rep x",
        "c5t intent new --rep=1 x",
        'git diff --"output"=pwn.txt',
        'git add -"f" calc.py',
        "git commit -mm --no-verify",
        "git commit -amm --amend",
        "git symbolic-ref HEAD refs/heads/outra",
        "ruff format --exclude --check .",
        "ruff format calc.py -- --check",
        "ruff check -oout.txt .",
        "ruff check -qo out.txt .",
        "git add -fv calc.py",
        "git add -Af calc.py",
        "git add --for calc.py",
        "pytest -pmeuplugin",
        "pytest -ocache_dir=x",
        "pytest --junit-xml=out.xml",
        "lizard -oout.txt .",
        "gitleaks detect -r out.json",
        "C:git.exe status",
        "git commit -m x fora_do_escopo.py",
        "git add -A",
        "git commit -am message",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    for command in (
        "c5t intent check --path calc.py",
        "git commit -m message",
        "git commit -q -m message",
        "ruff format --check .",
        "ruff format --diff .",
        "ruff check .",
        "pytest -q",
        "lizard .",
        "gitleaks detect",
        "git add calc.py",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def test_shell_allowlist_closes_lote8_expansion_findings(
    conn: sqlite3.Connection, repo: Path
) -> None:
    for command in (
        "git diff --\\output=pwn",
        "git diff --out\\put=f",
        r"git diff $'\x2d-output=f'",
        "git diff {--output=f,x}",
        "git diff *",
        "git diff ?",
        "git diff [ab]",
        "git diff --^output=f",
        "git diff --%output=f",
        r"ruff check --\fix .",
        r"git add --\force .",
        r"c5t intent new --\replace --replace-reason x",
        r"pytest --\junitxml=f",
        r"pyright --\createstub foo",
        r"gitleaks detect --\report-path=f",
        "ruff check --config fix=true .",
        "ruff check --config=output-file=pwn .",
        "ruff format --check --config cache-dir=pwn .",
        "complexipy -j .",
        "complexipy -c .",
        "complexipy --output-format json .",
        "lint-imports --cache-dir pwn",
        "python -m importlinter --cache-dir pwn",
        "pytest --cov=.",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    for command in (
        "git status",
        "git diff --stat",
        "git commit -m message",
        'git commit -m "message"',
        "git add calc.py",
        "ruff check .",
        "ruff format --check .",
        "pytest -q",
        "complexipy .",
        "lint-imports",
        "python -m importlinter",
        "gitleaks detect",
        "c5t intent check --path calc.py",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def _gate_commands(tmp_path: Path) -> tuple[str, ...]:
    work = tmp_path / "c5t-gate-test"
    work.mkdir(parents=True, exist_ok=True)
    profile = gate.load_profile("c5t-core")
    return gate.hook_commands(profile, work)


def test_gate_commands_are_allowed(conn: sqlite3.Connection, repo: Path, tmp_path: Path) -> None:
    for command in _gate_commands(tmp_path):
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def test_shell_allowlist_closes_lote9_flag_denylists(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    denied = (
        "pytest --pastebin=all",
        "pytest --debug=out.txt",
        "pytest --flag-inexistente",
        "pytest --cache-clear",
        "pytest --rootdir=/tmp",
        "pytest --pdb",
        "pytest --trace",
        "pyright --writebaseline",
        "git add -e calc.py",
        "git add --edit calc.py",
        "git add --pathspec-from-file=-",
        "complexipy --snapshot-create .",
        "complexipy --output-format json .",
        "ruff format .",
        "ruff format --check --config cache-dir=pwn .",
        "ruff check --output-file out.txt .",
        "ruff check -oout.txt .",
        "vulture c5t --min-confidence 101",
        "gitleaks detect --report-path out.json",
        "pylint --output-format=json c5t",
        "c5t gate --json out.json",
        "c5t gate --md out.md",
    )
    for command in denied:
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    allowed = (
        "git status",
        "git commit -m message",
        "git add calc.py",
        "ruff check .",
        "ruff format --check .",
        "pytest -q",
        "pyright c5t",
        "lizard .",
        "vulture c5t --min-confidence 80",
        "complexipy .",
        "gitleaks detect",
        "lint-imports",
        "python -m importlinter",
        "c5t gate",
        "c5t gate --no-tests",
    )
    for command in allowed:
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def _bash_argv(command: str, repo: Path) -> list[str]:
    return _bash_argvs((command,), repo)[0]


_STUBS = (
    "ruff",
    "pyright",
    "pytest",
    "gitleaks",
    "lint-imports",
    "lizard",
    "vulture",
    "complexipy",
    "pylint",
    "diff-cover",
    "git",
    "c5t",
    "python",
)
# One bash process parses every command with `eval` (the parser `bash -c` uses). Each
# tool is a function that prints the argv bash built for it, NUL-separated, then an end
# marker; `set --` keeps the loop's own positional parameters away from the commands.
_PRINT_ARGV = "{ for arg in \"$@\"; do printf '%s\\0' \"$arg\"; done; printf 'C5T_END\\0'; }"
_EVAL_EACH = (
    "".join(f"{name}() {_PRINT_ARGV}\n" for name in _STUBS)
    + 'commands=("$@"); set --; for command in "${commands[@]}"; do eval "$command"; done'
)


def _bash_argvs(commands: tuple[str, ...], repo: Path) -> list[list[str]]:
    bash = shutil.which("bash")
    if bash is None:
        pytest.fail("bash is required for the shell differential test")
    completed = run_tool(
        [bash, "-c", _EVAL_EACH, "bash", *commands],
        cwd=repo,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", "replace")
    parts = [part.decode("utf-8") for part in completed.stdout.split(b"\0")[:-1]]
    assert parts[-1:] == ["C5T_END"], completed.stdout
    argvs: list[list[str]] = [[]]
    for part in parts[:-1]:
        if part == "C5T_END":
            argvs.append([])
        else:
            argvs[-1].append(part)
    assert len(argvs) == len(commands), completed.stdout
    return argvs


def _allow_corpus(tmp_path: Path) -> tuple[str, ...]:
    return (
        *_gate_commands(tmp_path),
        "git status",
        "git diff --stat",
        "git status --short",
        "git commit -m message",
        "git commit -q -m message",
        'git commit -m "message"',
        'git commit -m "hello world"',
        'git commit -m "a""b"',
        '"git" status',
        'git "status"',
        "git   status",
        "git add calc.py",
        "pytest -q",
        'pytest -k "not slow"',
        'pytest -k "not"" slow"',
        "python -m pytest -q",
        "python -m importlinter",
        "c5t intent check --path calc.py",
        "c5t gate",
        "c5t gate --no-tests",
        "ruff check .",
        "ruff format --check .",
        "ruff format --diff .",
        "pyright c5t",
        "lizard .",
        "vulture c5t --min-confidence 80",
        "complexipy .",
        "gitleaks detect",
        "gitleaks detect --source .",
        "c5t intent note --id CI-1 --text x",
        f"complexipy --output-format json --output "
        f"{(tmp_path / 'c5t-reports' / 'complexipy.json').as_posix()}",
        "lint-imports",
    )


def test_allow_corpus_is_always_allowed(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    for command in _allow_corpus(tmp_path):
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def test_bash_argv_preserves_empty_argument(repo: Path) -> None:
    assert _bash_argv('git commit -m ""', repo) == ["commit", "-m", ""]


def test_shell_parser_matches_bash(repo: Path, tmp_path: Path) -> None:
    commands = _allow_corpus(tmp_path)
    assert commands

    for command, bash_argv in zip(commands, _bash_argvs(commands, repo), strict=True):
        hook_argv, error = intent._shell_argv(command)
        assert hook_argv is not None, (command, error)
        assert hook_argv[1:] == bash_argv, command


def test_shell_corpus_covers_every_executable(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    root = tmp_path.as_posix()
    cases = {
        "ruff": "ruff check .",
        "pyright": "pyright c5t",
        "pytest": "pytest -q",
        "gitleaks": "gitleaks detect",
        "lint-imports": "lint-imports",
        "lizard": "lizard .",
        "vulture": "vulture c5t --min-confidence 80",
        "complexipy": "complexipy .",
        "pylint": "pylint --disable=all c5t",
        "diff-cover": f"diff-cover {root}/coverage.xml --compare-branch=main --fail-under=85",
        "git": "git status",
        "c5t": "c5t gate",
        "python": "python -m pytest -q",
    }
    for executable, allowed in cases.items():
        assert _shell(conn, repo, "Bash", allowed, "claude") is True, executable
        denied = (
            f"{executable} gate --json out"
            if executable == "c5t"
            else f"{executable} --flag-inexistente"
        )
        assert _shell(conn, repo, "Bash", denied, "claude") is False, executable


def test_shell_allowlist_closes_lote10_scope_and_writes(
    conn: sqlite3.Connection, repo: Path
) -> None:
    for command in (
        "complexipy --output-format json --output src/c5t/verification/loop/intent.py",
        "complexipy --output src/c5t/verification/loop/intent.py",
        "pytest --cov-report=json:src/c5t/verification/loop/x.json",
        "pytest --cov-report=xml:src/c5t/verification/loop/x.xml",
        "git commit -F message.txt",
        "git commit --file=message.txt",
        "git commit --message=",
        "gitleaks detect /etc",
        "c5t gate stray",
        "c5t intent new --replace --replace-reason x",
        "c5t intent cancel --id CI-1 --reason x",
        "c5t intent new --kind chore --title x --scope /outside",
        "c5t intent new --kind chore --title x --scope calc.py",
        "git add -A",
        "git add -e calc.py",
        "git add --chmod=+x calc.py",
        "git add --pathspec-from-file=-",
        "git commit -m 'a --no-verify -m b'",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    for command in (
        "complexipy .",
        "pytest -q",
        "git add calc.py",
        "gitleaks detect --source .",
        "c5t gate --no-tests",
        "c5t intent check --path calc.py",
        "c5t intent note --id CI-1 --text x",
        "git commit -m message",
        'git commit -m "message"',
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is True, command


def test_shell_allowlist_closes_lote11_scope_findings(
    conn: sqlite3.Connection, repo: Path, tmp_path: Path
) -> None:
    dedicated = tmp_path / "c5t-reports"
    dedicated.mkdir()
    for command in (
        "c5t gate --config HARNESS_GATES.yaml",
        "git add .",
        "git add -A",
        f"complexipy --output-format json --output {tmp_path / 'outside.json'}",
        f"complexipy --output-format json --output {dedicated / '..' / 'outside.json'}",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    assert (
        _shell(
            conn,
            repo,
            "Bash",
            f"complexipy --output-format json --output {dedicated.as_posix()}/complexipy.json",
            "claude",
        )
        is True
    )
    assert _shell(conn, repo, "Bash", "git add calc.py", "claude") is True


def test_hook_rejects_cwd_outside_repo(conn: sqlite3.Connection, repo: Path) -> None:
    outside = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "tool_input": {"command": "git status", "cwd": str(repo.parent)}},
        repo=repo,
        host="claude",
    )
    assert outside.allowed is False
    assert "cwd" in outside.reason
    outside_top = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "cwd": str(repo.parent), "tool_input": {"command": "git status"}},
        repo=repo,
        host="claude",
    )
    assert outside_top.allowed is False
    assert "cwd" in outside_top.reason
    inside = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "tool_input": {"command": "git status", "cwd": str(repo)}},
        repo=repo,
        host="claude",
    )
    assert inside.allowed is True
    inside_top = intent.check_hook_payload(
        conn,
        {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git status"}},
        repo=repo,
        host="claude",
    )
    assert inside_top.allowed is True


def test_hook_rejects_cwd_outside_repo_for_edit_tools(conn: sqlite3.Connection, repo: Path) -> None:
    _open_scope(conn, repo)
    for tool in ("Write", "Edit"):
        outside_top = intent.check_hook_payload(
            conn,
            {
                "tool_name": tool,
                "cwd": str(repo.parent),
                "tool_input": {"file_path": "calc.py", "content": "VALUE = 1\n"},
            },
            repo=repo,
            host="claude",
        )
        assert outside_top.allowed is False, tool
        assert "cwd" in outside_top.reason
        outside_nested = intent.check_hook_payload(
            conn,
            {
                "tool_name": tool,
                "tool_input": {
                    "file_path": "calc.py",
                    "cwd": str(repo.parent),
                    "content": "VALUE = 1\n",
                },
            },
            repo=repo,
            host="claude",
        )
        assert outside_nested.allowed is False, tool
        inside_top = intent.check_hook_payload(
            conn,
            {
                "tool_name": tool,
                "cwd": str(repo),
                "tool_input": {"file_path": "calc.py", "content": "VALUE = 1\n"},
            },
            repo=repo,
            host="claude",
        )
        assert inside_top.allowed is True, tool
        inside_nested = intent.check_hook_payload(
            conn,
            {
                "tool_name": tool,
                "tool_input": {
                    "file_path": "calc.py",
                    "cwd": str(repo),
                    "content": "VALUE = 1\n",
                },
            },
            repo=repo,
            host="claude",
        )
        assert inside_nested.allowed is True, tool
        null_cwd = intent.check_hook_payload(
            conn,
            {
                "tool_name": tool,
                "cwd": None,
                "tool_input": {"file_path": "calc.py", "content": "VALUE = 1\n"},
            },
            repo=repo,
            host="claude",
        )
        assert null_cwd.allowed is True, tool


def test_git_add_rejects_root_and_directory_paths(conn: sqlite3.Connection, repo: Path) -> None:
    _open_scope(conn, repo)
    (repo / "c5t").mkdir()
    (repo / "c5t" / "x.py").write_text("X = 1\n", encoding="utf-8")
    for command in (
        "git add .",
        "git add ./.",
        "git add ././",
        "git add c5t/..",
        "git add src/c5t/verification/loop/..",
        "git add c5t",
        "git add tests",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command
    assert _shell(conn, repo, "Bash", "git add calc.py", "claude") is True
    assert _shell(conn, repo, "Bash", "git add tests/test_calc.py", "claude") is True


def test_git_add_rejects_pathspec_magic(conn: sqlite3.Connection, repo: Path) -> None:
    _open_scope(conn, repo)
    for command in (
        "git add :/",
        "git add :/.",
        "git add ://",
        "git add :/c5t",
        "git add :c5t",
    ):
        assert _shell(conn, repo, "Bash", command, "claude") is False, command


def test_patch_checks_diff_git_header(conn: sqlite3.Connection, repo: Path) -> None:
    _open_scope(conn, repo)
    patch = (
        "diff --git a/fora.py b/fora.py\n"
        "new file mode 100644\n"
        "index 0000000..e69de29\n"
        "diff --git a/calc.py b/calc.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1 +1 @@\n"
        "-VALUE = 0\n"
        "+VALUE = 1\n"
    )
    result = intent.check_hook_payload(
        conn,
        {"tool_name": "apply_patch", "tool_input": {"patchText": patch}},
        repo=repo,
    )
    assert result.allowed is False
    assert result.path == "fora.py"


def test_patch_rejects_codex_unified_polyglot() -> None:
    patch = (
        "*** Begin Patch\n"
        "*** Update File: calc.py\n"
        "*** End Patch\n"
        "diff --git a/fora.py b/fora.py\n"
        "--- a/fora.py\n"
        "+++ b/fora.py\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
    )
    with pytest.raises(intent.IntentValidationError):
        intent._patch_paths(patch)  # pyright: ignore[reportPrivateUsage]


def test_patch_rejects_codex_with_unified_header() -> None:
    patch = (
        "*** Begin Patch\n*** Update File: calc.py\n--- a/fora.py\n+++ b/fora.py\n*** End Patch\n"
    )
    with pytest.raises(intent.IntentValidationError, match="ambiguous patch"):
        intent._patch_paths(patch)  # pyright: ignore[reportPrivateUsage]


def test_patch_rejects_unified_with_codex_directive() -> None:
    patch = (
        "diff --git a/calc.py b/calc.py\n"
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "*** Update File: fora.py\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
    )
    with pytest.raises(intent.IntentValidationError, match="ambiguous patch"):
        intent._patch_paths(patch)  # pyright: ignore[reportPrivateUsage]


def test_patch_rejects_quoted_diff_git_paths() -> None:
    with pytest.raises(intent.IntentValidationError, match="quoted patch paths"):
        intent._patch_paths('diff --git "a/fora.py" "b/fora.py"\n')  # pyright: ignore[reportPrivateUsage]


def test_empty_allow_corpus_is_not_allowed(conn: sqlite3.Connection, repo: Path) -> None:
    assert _shell(conn, repo, "Bash", 'git commit -m ""', "claude") is False


def test_cli_disables_argument_abbreviations() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            [
                "intent",
                "new",
                "--replac",
                "x",
                "--kind",
                "chore",
                "--title",
                "t",
                "--scope",
                "calc.py",
            ]
        )
