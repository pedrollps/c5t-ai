"""`c5t merge`: the human-only local merge of one branch into main.

The command is deliberately small and fail-closed. It refuses to start without an
interactive terminal or from an agent host, it never pushes, it reuses
`intent.merge_check` as the authority, and it only ever fast-forwards after
tagging the branch tip it is about to move.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import IO, Final

from c5t.core.git import run_git
from c5t.core.policy import AGENT_ENV_MARKERS

from . import db, intent, paths

EXIT_OK: Final = 0
EXIT_BLOCKED: Final = 1
EXIT_ERROR: Final = 2
EXIT_REFUSED: Final = 3


class MergeError(RuntimeError):
    """A precondition or a git step failed; the state is reported, never guessed."""


class MergeDenied(MergeError):
    """`merge_check` refused the branch; nothing was tagged or merged."""

    def __init__(self, result: intent.MergeCheckResult) -> None:
        detail = result.reason
        if result.violations:
            detail = f"{detail}: {'; '.join(result.violations)}"
        super().__init__(detail)
        self.result = result


@dataclass(frozen=True)
class MergePlan:
    """Everything a confirmed merge needs, resolved before anything is written."""

    repo: Path
    branch: str
    base: str
    tag: str
    tip: str
    base_tip: str


def _is_tty(stream: IO[str] | None) -> bool:
    if stream is None:
        return False
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError, OSError):
        return False


def human_guard(
    stdin: IO[str] | None,
    stdout: IO[str] | None,
    env: Mapping[str, str],
    *,
    command: str = "c5t merge",
) -> str | None:
    """Return the refusal reason when this is not an attended human session."""
    if not _is_tty(stdin) or not _is_tty(stdout):
        return f"refused: {command} is human-only and needs an interactive terminal (TTY)"
    marker = next((name for name in AGENT_ENV_MARKERS if env.get(name)), "")
    if marker:
        return f"refused: {command} is human-only; agent marker {marker} is set"
    return None


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run_git([*args], cwd=repo, check=False, capture_output=True, text=True)


def _rev(repo: Path, ref: str) -> str:
    completed = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    if completed.returncode != 0:
        raise MergeError(f"cannot resolve {ref!r}: {completed.stderr.strip()}")
    return completed.stdout.strip()


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    completed = _git(repo, "merge-base", "--is-ancestor", ancestor, descendant)
    if completed.returncode not in (0, 1):
        raise MergeError(f"git merge-base failed: {completed.stderr.strip()}")
    return completed.returncode == 0


def _tag_exists(repo: Path, tag: str) -> bool:
    return _git(repo, "rev-parse", "--verify", f"refs/tags/{tag}").returncode == 0


def _tag_name(branch: str, today: date | None = None) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", branch).strip("-") or "branch"
    return f"pre-merge-{slug}-{(today or date.today()).strftime('%Y%m%d')}"


def _resolve_branch(repo: Path, branch: str | None, base: str) -> str:
    current = intent.current_branch(repo)
    if not current or current == "HEAD":
        raise MergeError("refusing to merge from a detached HEAD")
    target = branch or current
    if target != current:
        raise MergeError(f"run the merge from {target!r}; the current branch is {current!r}")
    if target == base:
        raise MergeError(f"current branch is the merge base {base!r}")
    return target


def prepare(
    conn: sqlite3.Connection,
    repo: Path,
    *,
    branch: str | None = None,
    base: str = "main",
    tag: str | None = None,
) -> MergePlan:
    """Resolve the plan and run every read-only check before anything is written."""
    target = _resolve_branch(repo, branch, base)
    tip = _rev(repo, target)
    base_tip = _rev(repo, f"refs/heads/{base}")
    if _base_checked_out_elsewhere(repo, base):
        raise MergeError(f"{base} is checked out in another worktree")
    if not _is_ancestor(repo, base, tip):
        raise MergeError(f"{base} cannot fast-forward to {target}; rebase or merge by hand")
    checked = intent.merge_check(conn, repo=repo, base=base)
    if not checked.allowed:
        raise MergeDenied(checked)
    name = tag or _tag_name(target)
    if _tag_exists(repo, name):
        raise MergeError(f"tag {name!r} already exists")
    return MergePlan(repo=repo, branch=target, base=base, tag=name, tip=tip, base_tip=base_tip)


def _base_checked_out_elsewhere(repo: Path, base: str) -> bool:
    completed = _git(repo, "worktree", "list", "--porcelain")
    if completed.returncode != 0:
        raise MergeError(f"cannot inspect worktrees: {completed.stderr.strip()}")
    path = ""
    for line in completed.stdout.splitlines():
        if line.startswith("worktree "):
            path = line.removeprefix("worktree ")
        elif line == f"branch refs/heads/{base}" and Path(path).resolve() != repo.resolve():
            return True
    return False


def _create_tag(plan: MergePlan) -> None:
    message = f"pre merge {plan.branch} into {plan.base}"
    completed = _git(plan.repo, "tag", "-a", plan.tag, plan.base_tip, "-m", message)
    if completed.returncode != 0:
        raise MergeError(f"cannot create tag {plan.tag!r}: {completed.stderr.strip()}")


def _switch(plan: MergePlan) -> None:
    completed = _git(plan.repo, "switch", plan.base)
    if completed.returncode != 0:
        raise MergeError(f"cannot switch to {plan.base!r}: {completed.stderr.strip()}")


def _fast_forward(plan: MergePlan) -> None:
    completed = _git(plan.repo, "merge", "--ff-only", plan.tip)
    if completed.returncode != 0:
        raise MergeError(f"fast-forward failed: {completed.stderr.strip()}")


def _assert_tip(plan: MergePlan) -> None:
    head = _rev(plan.repo, "HEAD")
    if head != plan.tip:
        raise MergeError(f"{plan.base} is at {head[:8]}, expected {plan.tip[:8]}")


def execute(plan: MergePlan) -> None:
    """Tag the immutable anchor, move the base, and verify the fast-forward landed."""
    _create_tag(plan)
    _switch(plan)
    _fast_forward(plan)
    _assert_tip(plan)


def _confirm(plan: MergePlan, stdin: IO[str], stdout: IO[str]) -> bool:
    print(f"c5t merge: {plan.branch} -> {plan.base} at {plan.tip[:8]}", file=stdout)
    print(f"pre-merge tag: {plan.tag}", file=stdout)
    print(f"confirm merge {plan.branch} into {plan.base}? [y/N] ", end="", file=stdout)
    stdout.flush()
    return stdin.readline().strip().lower() in {"y", "yes"}


def _report(plan: MergePlan, stdout: IO[str]) -> None:
    print(f"merged {plan.branch} into {plan.base} at {plan.tip[:8]}", file=stdout)
    print(f"restore point: tag {plan.tag}", file=stdout)
    print("no push was performed; push manually if the remote should follow", file=stdout)


def _open_plan(
    repo: Path,
    *,
    branch: str | None,
    base: str,
    tag: str | None,
    db_path: Path | None,
) -> MergePlan:
    with closing(db.connect(db_path)) as conn:
        db.require_current_schema(conn)
        return prepare(conn, repo, branch=branch, base=base, tag=tag)


def run(
    args: argparse.Namespace,
    *,
    stdin: IO[str] | None = None,
    stdout: IO[str] | None = None,
    env: Mapping[str, str] | None = None,
    db_path: Path | None = None,
) -> int:
    """Run the wrapper; the guard is the first thing that can fail."""
    inp = sys.stdin if stdin is None else stdin
    out = sys.stdout if stdout is None else stdout
    refusal = human_guard(inp, out, os.environ if env is None else env)
    if refusal:
        print(refusal, file=sys.stderr)
        return EXIT_REFUSED
    repo = (args.repo or paths.repo_root()).resolve()
    try:
        plan = _open_plan(repo, branch=args.branch, base=args.base, tag=args.tag, db_path=db_path)
        if not _confirm(plan, inp, out):
            print("c5t merge: aborted without confirmation", file=sys.stderr)
            return EXIT_REFUSED
        execute(plan)
    except MergeDenied as exc:
        print(f"c5t merge: denied: {exc}", file=sys.stderr)
        return EXIT_BLOCKED
    except (MergeError, db.MigrationError, intent.IntentError) as exc:
        print(f"c5t merge: {exc}", file=sys.stderr)
        return EXIT_ERROR
    _report(plan, out)
    return EXIT_OK
