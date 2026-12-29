"""Where Codex reads hook files, whether the c5t shim is in one, and the entry to install.

Locations from the official hooks docs: managed /etc/codex/hooks.json (macOS/Linux) or
%ProgramData%\\OpenAI\\Codex\\hooks.json (Windows), user $CODEX_HOME/hooks.json, and project
.codex/hooks.json. A project file sits in the worktree, where the agent could edit it, so it
never counts as the hook being installed.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from .. import hook_config
from ..contract import HookState
from .session_log import codex_home


def managed_file() -> Path:
    if sys.platform == "win32":
        return Path(
            os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "OpenAI", "Codex", "hooks.json"
        )
    return Path("/etc/codex/hooks.json")


def state(workdir: Path) -> HookState:
    warnings = []
    if (workdir / ".codex" / "hooks.json").exists():
        warnings.append("worktree has .codex/hooks.json (agent-editable; protected, not trusted)")
    managed, user = managed_file(), codex_home() / "hooks.json"
    found = hook_config.first_with_shim([managed, user])
    if found == user:
        warnings.append("user-level Codex hooks need trusting once with /hooks in the TUI")
    if found is None:
        return HookState("missing", None, tuple(warnings))
    return HookState("installed", str(found), tuple(warnings))


def render(shim: str, hook_argv: Sequence[str]) -> str:
    command = hook_config.shim_command(shim, "codex", hook_argv)
    entry = {
        "hooks": {
            "PreToolUse": [{"hooks": [{"type": "command", "command": command, "timeout": 30}]}]
        }
    }
    return json.dumps(entry, indent=2)
