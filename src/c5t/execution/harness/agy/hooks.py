"""Where Antigravity CLI reads hook files, whether the c5t shim is in one, and the entry to install.

Locations from the official hooks docs: global ~/.gemini/config/hooks.json and workspace
.agents/hooks.json. A workspace file sits in the worktree, where the agent could edit it, so
it never counts. Antigravity runs user and workspace hooks FAIL-OPEN (a crash lets the tool
call through), so the shim itself answers "deny" on any error instead of crashing.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from .. import hook_config
from ..contract import HookState


def global_file() -> Path:
    return Path.home() / ".gemini" / "config" / "hooks.json"


def state(workdir: Path) -> HookState:
    warnings = ["Antigravity hooks fail open; only the shim's own deny answer blocks"]
    if (workdir / ".agents" / "hooks.json").exists():
        warnings.append("worktree has .agents/hooks.json (agent-editable; protected, not trusted)")
    found = hook_config.first_with_shim([global_file()])
    if found is None:
        return HookState("missing", None, tuple(warnings))
    return HookState("installed", str(found), tuple(warnings))


def render(shim: str, hook_argv: Sequence[str]) -> str:
    command = hook_config.shim_command(shim, "agy", hook_argv)
    entry = {
        "c5t-scope": {
            "PreToolUse": [
                {"matcher": ".*", "hooks": [{"type": "command", "command": command, "timeout": 30}]}
            ]
        }
    }
    return json.dumps(entry, indent=2)
