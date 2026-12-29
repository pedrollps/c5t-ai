"""Fail-closed judge for non-Python repositories (Conduit / TS).

The configuration always comes from the repository's main branch. A branch can never
change its own commands, test count or report path.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import tomllib
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, cast

from c5t.core.git import run_git
from c5t.core.process import run_tool, start_tool
from c5t.verification.loop.judge_winjob import taskkill_path

from . import receipt_schema

CONFIG_PATH = ".c5t/judge.toml"
LOCKFILE = "pnpm-lock.yaml"
REQUIRED_COMMANDS = ("check", "test", "build")
ALLOWED_ENV = {
    "APPDATA",
    "COMSPEC",
    "CI",
    "HOME",
    "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS",
    "OS",
    "PATH",
    "PATHEXT",
    "PROGRAMDATA",
    "PROCESSOR_ARCHITECTURE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERPROFILE",
}


class ExternalJudgeError(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class ExternalConfig:
    commands: dict[str, tuple[str, ...]]
    timeout_s: int
    min_tests: int
    test_report: str


@dataclass(frozen=True)
class CommandResult:
    name: str
    argv: tuple[str, ...]
    returncode: int
    seconds: float
    output_tail: str


@dataclass(frozen=True)
class TestStats:
    total: int
    passed: int
    failed: int


def _git(repo: Path, *args: str) -> str:
    done = run_git([*args], cwd=repo, capture_output=True, text=True, check=False, timeout=60)
    if done.returncode != 0:
        raise ExternalJudgeError("git_failed", f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def _read_config(repo: Path, ref: str) -> tuple[ExternalConfig, str]:
    try:
        raw = _git(repo, "show", f"{ref}:{CONFIG_PATH}")
        blob = _git(repo, "rev-parse", f"{ref}:{CONFIG_PATH}")
    except ExternalJudgeError as exc:
        raise ExternalJudgeError("config_missing", f"judge config missing on {ref}") from exc
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise ExternalJudgeError("config_invalid", f"judge config is not TOML: {exc}") from exc
    return _parse_config(data), blob


def _parse_config(data: dict[str, object]) -> ExternalConfig:
    problems = receipt_schema.problems("external_judge_config", data)
    if problems:
        raise ExternalJudgeError("config_invalid", "; ".join(problems))
    config = cast(dict[str, Any], data)
    if not _safe_relative(config["test_report"]):
        raise ExternalJudgeError("config_invalid", "test_report must be a relative path")
    commands = {name: tuple(argv) for name, argv in config["commands"].items()}
    return ExternalConfig(
        commands, config.get("timeout_s", 900), config.get("min_tests", 1), config["test_report"]
    )


def _safe_relative(value: str) -> bool:
    if not value or "\\" in value or ":" in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and ".." not in path.parts


@contextmanager
def _worktree(repo: Path, sha: str) -> Generator[Path, None, None]:
    temp = Path(tempfile.mkdtemp(prefix="c5t-ext-"))
    tree = temp / "tree"
    try:
        _git(repo, "worktree", "add", "--detach", str(tree), sha)
        yield tree
    finally:
        run_git(
            ["worktree", "remove", "--force", str(tree)],
            cwd=repo,
            capture_output=True,
            check=False,
            timeout=60,
        )
        run_git(["worktree", "prune"], cwd=repo, capture_output=True, check=False, timeout=60)
        shutil.rmtree(temp, ignore_errors=True)


def _resolve_argv(argv: tuple[str, ...], worktree: Path) -> tuple[str, ...]:
    tool = argv[0]
    candidate = Path(tool)
    if not candidate.is_absolute():
        candidate = worktree / candidate
    resolved = str(candidate) if candidate.is_file() else shutil.which(tool)
    if not resolved:
        raise ExternalJudgeError("tool_missing", f"required tool not found: {tool}")
    if Path(resolved).suffix.lower() in {".cmd", ".bat"}:
        return ("cmd.exe", "/d", "/s", "/c", resolved, *argv[1:])
    return (resolved, *argv[1:])


def _env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key in ALLOWED_ENV}


def _kill_tree(process: subprocess.Popen[str]) -> None:
    """Kill the direct child and, on POSIX, its process group."""
    if os.name == "nt":
        run_tool(
            [taskkill_path(), "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
            timeout=5,
        )
        return
    import signal

    with suppress(ProcessLookupError, OSError):
        os.killpg(process.pid, signal.SIGKILL)
    process.kill()


def _run(config: ExternalConfig, worktree: Path, name: str) -> CommandResult:
    raw = config.commands[name]
    argv = _resolve_argv(raw, worktree)
    started = time.monotonic()
    kwargs: dict[str, object] = {
        "cwd": worktree,
        "env": _env(),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "start_new_session": os.name != "nt",
    }
    try:
        process = start_tool(list(argv), **kwargs)  # type: ignore[arg-type]
    except OSError as exc:
        raise ExternalJudgeError("tool_missing", f"{name} could not start: {exc}") from exc
    try:
        out, err = process.communicate(timeout=config.timeout_s)
    except subprocess.TimeoutExpired as exc:
        _kill_tree(process)
        process.communicate()
        raise ExternalJudgeError("command_timeout", f"{name} timed out") from exc
    tail = ((out or "") + (err or ""))[-500:]
    return CommandResult(name, argv, process.returncode, round(time.monotonic() - started, 3), tail)


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    done = run_git(
        ["merge-base", "--is-ancestor", ancestor, descendant],
        cwd=repo,
        capture_output=True,
        check=False,
        timeout=60,
    )
    return done.returncode == 0


def _report_path(worktree: Path, report: str) -> Path:
    path = (worktree / report).resolve()
    if not path.is_relative_to(worktree.resolve()):
        raise ExternalJudgeError("tests_invalid", f"test report escapes worktree: {report}")
    return path


def _remove_report(worktree: Path, report: str) -> None:
    path = _report_path(worktree, report)
    if path.is_file():
        path.unlink()


def _test_stats(worktree: Path, report: str) -> TestStats:
    path = _report_path(worktree, report)
    if not path.is_file():
        raise ExternalJudgeError("tests_missing", f"test report not found: {report}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExternalJudgeError("tests_invalid", f"test report is not JSON: {exc}") from exc
    problems = receipt_schema.problems("external_test_report", data)
    if problems:
        raise ExternalJudgeError("tests_invalid", "; ".join(problems))
    return TestStats(data["numTotalTests"], data["numPassedTests"], data["numFailedTests"])


def _lockfile_changed(repo: Path, base: str, target: str) -> bool:
    def blob(ref: str) -> str:
        try:
            return _git(repo, "rev-parse", f"{ref}:{LOCKFILE}")
        except ExternalJudgeError:
            return ""

    return blob(base) != blob(target)


def _trusted_revisions(repo: Path, base: str, commit: str) -> tuple[str, str]:
    main = _git(repo, "rev-parse", "--verify", "refs/heads/main")
    base_sha = _git(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
    target_sha = _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}")
    if base_sha != main:
        raise ExternalJudgeError("base_unverifiable", "base is not the tip of main")
    if not _is_ancestor(repo, main, target_sha):
        raise ExternalJudgeError("base_unverifiable", "target is not a descendant of main")
    return main, target_sha


def run_external_judge(
    repo: Path, *, base: str = "main", commit: str = "HEAD", kind: str = "feature"
) -> dict[str, object]:
    """Run the external judge for one commit; never trust the caller's tree hash."""
    repo = repo.resolve()
    main, target_sha = _trusted_revisions(repo, base, commit)
    config, config_blob = _read_config(repo, main)
    if _lockfile_changed(repo, main, target_sha):
        raise ExternalJudgeError("lockfile_changed", "pnpm-lock.yaml changed without approval")
    tree_sha = _git(repo, "rev-parse", f"{target_sha}^{{tree}}")
    results: list[CommandResult] = []
    with _worktree(repo, target_sha) as tree:
        _remove_report(tree, config.test_report)
        for name in ("install", *REQUIRED_COMMANDS, "typecheck"):
            if name in config.commands:
                result = _run(config, tree, name)
                results.append(result)
                if result.returncode != 0:
                    detail = f"{name} failed with {result.returncode}"
                    if result.output_tail:
                        detail = f"{detail}: {result.output_tail}"
                    raise ExternalJudgeError("command_failed", detail)
        stats = _test_stats(tree, config.test_report)
    if stats.total < config.min_tests or stats.passed < config.min_tests or stats.failed != 0:
        raise ExternalJudgeError(
            "tests_vacuous",
            f"total={stats.total} passed={stats.passed} failed={stats.failed}",
        )
    receipt = {
        "judge_hash": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "config_blob": config_blob,
        "staged_tree_sha": tree_sha,
        "base_sha": main,
        "target_sha": target_sha,
        "test_count": stats.total,
        "tests": {"total": stats.total, "passed": stats.passed, "failed": stats.failed},
        "commands": [
            {
                "name": r.name,
                "argv": list(r.argv),
                "returncode": r.returncode,
                "seconds": r.seconds,
            }
            for r in results
        ],
    }
    return {"allowed": True, "reason": "external commands passed", "kind": kind, "receipt": receipt}


def judge_external(repo: Path, *, base: str, commit: str, kind: str) -> dict[str, object]:
    try:
        return run_external_judge(repo, base=base, commit=commit, kind=kind)
    except ExternalJudgeError as exc:
        return {"allowed": False, "reason": exc.reason, "detail": exc.detail}
