"""Git plumbing, staged paths, commands and the base worktree.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

# D1 retry: scope change for failed-scope guard (2026-12-09)
from c5t.core.git import run_git
from c5t.core.process import run_tool

from .intent_model import (
    _RUNNER,
    TEST_TIMEOUT_S,
    BaseProbeMissing,
    CheckResult,
    GitError,
    Intent,
    IntentError,
    IntentScopeError,
    IntentValidationError,
    IntentVerificationError,
)

__all__ = [
    "_base_probe_source",
    "_base_worktree",
    "_branch_check",
    "_changed_paths",
    "_diff_entries",
    "_git",
    "_path_key",
    "_reject_chore_production",
    "_run_tests",
    "_staged_entry",
    "_touches_production",
    "current_branch",
    "run_command",
    "staged_paths",
]


def current_branch(repo: Path) -> str:
    result = _git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    branch = result.stdout.strip()
    if result.returncode != 0 or not branch:
        raise GitError("detached_head", "HEAD is detached; checkout a named branch")
    return branch


def _path_key(text: str) -> str:
    return os.path.normcase(text).replace("\\", "/").strip("/")


def _git(
    repo: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return run_git(
        [*args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _staged_entry(tokens: list[str], index: int) -> tuple[list[str], int]:
    status = tokens[index]
    index += 1
    if not status:
        return [], index
    if index >= len(tokens):
        raise IntentError("malformed git diff status output")
    code = status[0]
    if code == "U":
        raise IntentScopeError(f"unmerged staged path: {tokens[index]}")
    if code == "R":
        if index + 1 >= len(tokens):
            raise IntentError("malformed git diff rename output")
        return [tokens[index], tokens[index + 1]], index + 2
    if code == "C":
        index += 1
        if index >= len(tokens):
            raise IntentError("malformed git diff copy output")
    return [tokens[index]], index + 1


def staged_paths(repo: Path) -> list[str]:
    """Return staged paths including deletes, typechanges, and both rename sides."""
    result = _git(repo, "diff", "--cached", "--name-status", "-M", "-z", "--diff-filter=ACDMRTU")
    if result.returncode != 0:
        raise IntentError(f"git diff failed: {result.stderr.strip()}")
    tokens = result.stdout.split("\0")
    paths: list[str] = []
    index = 0
    while index < len(tokens):
        entry, index = _staged_entry(tokens, index)
        paths.extend(entry)
    return paths


def _branch_check(intent: Intent, branch: str | None) -> CheckResult | None:
    if branch is None or (branch != "" and intent.branch == branch):
        return None
    return CheckResult(
        False, f"intent {intent.intent_id} belongs to another branch", intent.intent_id, ""
    )


def run_command(command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run one declared test command without a shell.

    The command is parsed with :mod:`shlex`; shell metacharacters are not
    interpreted. The declared command is still user-authored, so this is not a
    sandbox -- it only removes the extra shell layer.
    """
    env = dict(os.environ)
    env.pop("GIT_INDEX_FILE", None)
    argv = shlex.split(command, posix=True)
    if not argv:
        return subprocess.CompletedProcess(command, 2, "", "empty command")
    return run_tool(
        argv,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=TEST_TIMEOUT_S,
    )


@contextmanager
def _base_worktree(repo: Path, base: str) -> Generator[Path, None, None]:
    temp = Path(tempfile.mkdtemp(prefix="c5t-base-"))
    worktree = temp / "wt"
    env = dict(os.environ)
    env.pop("GIT_INDEX_FILE", None)
    added = _git(repo, "worktree", "add", "--detach", str(worktree), base, env=env)
    if added.returncode != 0:
        shutil.rmtree(temp, ignore_errors=True)
        raise IntentVerificationError(f"cannot create base worktree: {added.stderr.strip()}")
    try:
        yield worktree
    finally:
        _git(repo, "worktree", "remove", "--force", str(worktree), env=env)
        _git(repo, "worktree", "prune", env=env)
        shutil.rmtree(temp, ignore_errors=True)


@contextmanager
def _base_probe_source(repo: Path, base_sha: str) -> Generator[Path, None, None]:
    """The probe is judge surface: always the BASE bytes, never S's. No fallback.

    A base without the probe cannot judge, and S's probe would decide the base's verdict;
    the caller turns :class:`BaseProbeMissing` into INDETERMINATE `base_probe_missing`.
    """
    commit = _git(repo, "rev-parse", "--verify", f"{base_sha}^{{commit}}")
    if commit.returncode != 0:
        raise IntentVerificationError(f"base commit invalid: {base_sha}")
    result = _git(repo, "show", f"{base_sha}:src/c5t/verification/loop/pytest_probe.py")
    if result.returncode != 0:
        raise BaseProbeMissing(
            f"base has no src/c5t/verification/loop/pytest_probe.py "
            f"at {base_sha[:8]}: {result.stderr.strip()}"
        )
    with tempfile.TemporaryDirectory(prefix="c5t-judge-", ignore_cleanup_errors=True) as raw:
        path = Path(raw) / "pytest_probe.py"
        path.write_text(result.stdout, encoding="utf-8", newline="\n")
        yield path


def _run_tests(tests: Sequence[str], cwd: Path, runner: _RUNNER) -> int:
    result: subprocess.CompletedProcess[str] | None = None
    for command in tests:
        result = runner(command, cwd)
        if result.returncode != 0:
            return result.returncode
    return 0 if result is None else result.returncode


def _touches_production(scope: Sequence[str]) -> bool:
    return any(
        entry in {"c5t", "src/c5t"} or entry.startswith(("c5t/", "src/c5t/"))
        for entry in map(_path_key, scope)
    )


def _reject_chore_production(kind: str, scope: Sequence[str]) -> None:
    if kind == "chore" and _touches_production(scope):
        raise IntentValidationError("chore cannot touch production src/c5t/verification/loop/**")


def _diff_entries(repo: Path, base_sha: str, *, cached: bool) -> list[tuple[str, str, str, str]]:
    args = ["diff", "--name-status", "-z", "-M"]
    if cached:
        args.append("--cached")
    args.append(base_sha)
    result = _git(repo, *args)
    if result.returncode != 0:
        raise IntentVerificationError(f"git diff failed: {result.stderr.strip()}")
    tokens = iter(result.stdout.split("\0"))
    entries: list[tuple[str, str, str, str]] = []
    source = "index" if cached else "worktree"
    for status in tokens:
        if not status:
            continue
        if status[0] in "RC":
            old = next(tokens, "")
            path = next(tokens, "")
            entries.append((status, path, old if status[0] == "R" else "", source))
        else:
            path = next(tokens, "")
            entries.append((status, path, "", source))
    return entries


def _changed_paths(repo: Path, base: str) -> list[str]:
    result = _git(repo, "diff", "--name-only", base)
    if result.returncode != 0:
        raise IntentVerificationError(f"git diff failed: {result.stderr.strip()}")
    changed = {
        line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()
    }
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard")
    if untracked.returncode != 0:
        raise IntentVerificationError(f"git ls-files failed: {untracked.stderr.strip()}")
    changed.update(
        line.strip().replace("\\", "/") for line in untracked.stdout.splitlines() if line.strip()
    )
    return sorted(changed)
