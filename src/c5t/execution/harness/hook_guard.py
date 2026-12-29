"""The shim's own first check: denies a call that touches a harness's config or the hook itself.

It runs before the c5t hook is asked, so an agent can't switch off or steer its own guard even
if the hook's rules miss a path. Guarded: the home config folders of Pi, Codex, Antigravity,
Copilot and Claude Code (they also hold sign-in tokens, so reads count too); in a worktree the
harness config and instruction files and c5t's own .c5t/ state (protected.HARNESS_CONFIG,
writes and commands, so an agent can't OK its own plan); and the shim and hook programs. The
judge's files (criteria.toml, ...) stay the hook's job.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePath
from typing import Any

from .protected import HARNESS_CONFIG, is_protected

SHELL_HINTS = re.compile(
    r"(?:^|[\s/\\\"'=:;(])\.(?:pi|codex|gemini|agents|opencode|copilot|c5t)(?:[/\\\s\"';)]|$)"
    r"|\.git[/\\](?:hooks|config)|core\.hookspath|\.github[/\\](?:hooks|copilot)"
    r"|\.claude[/\\]settings|\b(?:agents|agents\.override|claude|gemini)\.md\b"
    r"|\.github[/\\]instructions|copilot-instructions\.md"
    r"|\bplan\s+ok\b|plan_ok\.json"
    # a folder named through its variable ($PI_CODING_AGENT_DIR/..., %CODEX_HOME%\...)
    r"|\b(?:PI_CODING_AGENT_DIR|CODEX_HOME|COPILOT_HOME)\b|%programdata%|\$env:programdata",
    re.IGNORECASE,
)


def config_dirs(env: Mapping[str, str] | None = None, home: Path | None = None) -> list[Path]:
    """Home folders where the harnesses keep settings, hooks, extensions and sign-in tokens."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    out = [
        home / ".pi",
        home / ".agents",
        Path(env.get("CODEX_HOME") or home / ".codex"),
        home / ".gemini",
        Path(env.get("COPILOT_HOME") or home / ".copilot"),
        home / ".claude",
    ]
    if env.get("PI_CODING_AGENT_DIR"):
        out.append(Path(env["PI_CODING_AGENT_DIR"]))
    if sys.platform == "win32":
        data = env.get("PROGRAMDATA", r"C:\ProgramData")
        out += [Path(data, "OpenAI", "Codex"), Path(data, "GitHub", "Copilot")]
    else:
        out += [Path("/etc/codex"), Path("/etc/github-copilot")]  # Copilot admin policy hooks
    return [_absolute(p) for p in out]


def _absolute(path: Path) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _full(raw: str, cwd: Path) -> Path:
    path = Path(os.path.expanduser(raw))
    full = path if path.is_absolute() else cwd / path
    try:
        return full.resolve(strict=False)  # a symlink in the worktree can't hide a target
    except (OSError, RuntimeError):
        return _absolute(full)


def refusal(
    call: Mapping[str, Any],
    guarded_files: Sequence[str],
    dirs: Sequence[Path] | None = None,
) -> str:
    """Why the call must be denied before the hook is asked; empty when the hook decides."""
    cwd = _absolute(Path(str(call.get("cwd") or ".")))
    guard = _Guard(cwd, config_dirs() if dirs is None else dirs, guarded_files)
    kind = str(call.get("kind") or "other")
    for raw in call.get("paths") or []:
        reason = _path_refusal(str(raw), kind, guard)
        if reason:
            return reason
    command = call.get("command")
    return _command_refusal(str(command), guard) if kind == "exec" and command else ""


class _Guard:
    def __init__(self, cwd: Path, dirs: Sequence[Path], guarded_files: Sequence[str]) -> None:
        self.cwd = cwd
        self.dirs = list(dirs)
        self.files = {_full(f, cwd) for f in guarded_files if f}


def _path_refusal(raw: str, kind: str, guard: _Guard) -> str:
    full = _full(raw, guard.cwd)
    if full in guard.files:
        return f"{raw}: the hook and its shim can't be touched by the agent"
    if any(_inside(full, d) or _inside(full, d.resolve()) for d in guard.dirs):
        return f"{raw}: harness config and sign-in folder"
    if kind != "read" and is_protected(PurePath(full).as_posix(), HARNESS_CONFIG):
        return f"{raw}: harness config or instruction file"
    return ""


def _command_refusal(command: str, guard: _Guard) -> str:
    text = command.replace("\\", "/").lower()
    needles = [p.as_posix().lower() for p in (*guard.dirs, *guard.files)]
    if any(n in text for n in needles) or SHELL_HINTS.search(command):
        return "command names a harness config, instruction file or the hook itself"
    return ""
