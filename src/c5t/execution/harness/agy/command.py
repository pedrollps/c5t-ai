"""Builds the `agy` headless command: stream-json in and out, settings file that limits tools.

Antigravity has no read-only flag. Read-only here = agentMode "plan", toolPermission "strict"
and deny rules for writes, commands, MCP and URL actions, plus the terminal sandbox. In
headless mode a refused tool is soft-denied: the run goes on and says so on stderr.
Flags from the official CLI and headless docs: --input-format, --output-format, --settings,
--sandbox, --model, -p.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..contract import Mode, Task

SETTINGS_FILE = "agy-settings.json"
READ_ONLY_DENY = (
    "write_file(*)",
    "command(*)",
    "mcp(*)",
    "execute_url(*)",
    "unsandboxed(*)",
)


def settings(task: Task, protected_abs: list[str]) -> dict[str, object]:
    if task.mode is Mode.READ_ONLY:
        return {
            "agentMode": "plan",
            "toolPermission": "strict",
            "artifactReviewPolicy": "asks-for-review",
            "permissions": {"deny": list(READ_ONLY_DENY)},
        }
    deny = [f"write_file({p})" for p in protected_abs] + ["unsandboxed(*)"]
    return {
        "agentMode": "accept-edits",
        "toolPermission": "request-review",
        "permissions": {"deny": deny},
    }


def write_settings(task: Task, protected_abs: list[str]) -> Path:
    path = task.run_dir / SETTINGS_FILE
    path.write_text(
        json.dumps(settings(task, protected_abs), indent=2), encoding="utf-8", newline="\n"
    )
    return path


def argv(exe: str, task: Task, settings_path: Path, *, prompt_in_argv: bool) -> list[str]:
    """Default: the prompt goes on stdin as one stream-json user event (no argv limits)."""
    out = [exe]
    if prompt_in_argv:
        out += ["-p", task.prompt, "--output-format", "stream-json"]
    else:
        out += ["--input-format", "stream-json", "--output-format", "stream-json"]
    out += ["--settings", str(settings_path), "--sandbox"]
    if task.model:
        out += ["--model", task.model]
    return out


def stdin_text(task: Task, *, prompt_in_argv: bool) -> str:
    if prompt_in_argv:
        return ""
    return json.dumps({"event": "user", "message": {"content": task.prompt}}) + "\n"


def version_argv(exe: str) -> list[str]:
    return [exe, "--version"]


def login_status_argv(exe: str) -> list[str]:
    """`agy login --status` exits 0 when signed in (official CLI reference)."""
    return [exe, "login", "--status"]
