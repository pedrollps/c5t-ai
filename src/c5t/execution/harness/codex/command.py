"""Builds the `codex exec` command line: prompt on stdin, JSONL events out, sandbox by mode.

Flags used, all from the official non-interactive docs: --json, -o/--output-last-message,
--sandbox read-only|workspace-write, --model, --cd, --skip-git-repo-check, --ephemeral, and
`-` as the prompt so Codex reads it from stdin.
"""

from __future__ import annotations

from pathlib import Path

from ..contract import Mode, Task

SANDBOX = {Mode.READ_ONLY: "read-only", Mode.WRITE: "workspace-write"}
LAST_MESSAGE = "codex-last-message.md"


def argv(
    exe: str, task: Task, *, skip_git_check: bool = False, ephemeral: bool = False
) -> list[str]:
    out = [exe, "exec", "--json", "--sandbox", SANDBOX[task.mode], "--cd", str(task.workdir)]
    if task.model:
        out += ["--model", task.model]
    if skip_git_check:
        out.append("--skip-git-repo-check")
    if ephemeral:
        out.append("--ephemeral")
    out += ["--output-last-message", str(last_message_path(task.run_dir)), "-"]
    return out


def last_message_path(run_dir: Path) -> Path:
    return run_dir / LAST_MESSAGE


def version_argv(exe: str) -> list[str]:
    return [exe, "--version"]


def login_status_argv(exe: str) -> list[str]:
    """`codex login status` exits 0 when credentials are present (official docs)."""
    return [exe, "login", "status"]
