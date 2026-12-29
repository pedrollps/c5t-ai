"""Where Pi loads the c5t scope extension, whether it is installed, and the file to install.

Pi has no hook file: a global extension (~/.pi/agent/extensions/, or $PI_CODING_AGENT_DIR)
listens to `tool_call`, which fires before a tool runs and can block it. Nothing here writes
the extension: installing it is a step on the owner's PC, with their yes.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from importlib import resources
from pathlib import Path

from ..contract import HookState

FILE_NAME = "c5t-scope.js"
MARKER = "c5t scope hook for Pi"
PLACEHOLDER = '/* C5T_SHIM_ARGV */ ["c5t-hook-shim", "--harness", "pi", "--"] /* END */'


def agent_dir() -> Path:
    raw = os.environ.get("PI_CODING_AGENT_DIR")
    return Path(raw) if raw else Path.home() / ".pi" / "agent"


def extension_file() -> Path:
    return agent_dir() / "extensions" / FILE_NAME


def template() -> str:
    return (
        resources.files("c5t.execution.harness.pi")
        .joinpath("scope_extension.mjs")
        .read_text("utf-8")
    )


def render(shim: str, hook_argv: Sequence[str]) -> str:
    """The extension with the shim command baked in (no shell, one argv list)."""
    argv = json.dumps([shim, "--harness", "pi", "--", *hook_argv])
    text = template()
    if PLACEHOLDER not in text:
        raise RuntimeError("scope_extension.mjs lost its SHIM_ARGV placeholder")
    return text.replace(PLACEHOLDER, f"/* C5T_SHIM_ARGV */ {argv} /* END */")


def state(workdir: Path) -> HookState:
    warnings = []
    if (workdir / ".pi" / "extensions").exists():
        warnings.append(
            "worktree has .pi/extensions (could change a call after the check; "
            "worker runs must set C5T_WORKER=1 so Pi doesn't trust the project)"
        )
    path = extension_file()
    try:
        text = path.read_text("utf-8")
    except OSError:
        return HookState("missing", None, tuple(warnings))
    if MARKER not in text or "c5t-hook-shim" not in text or '"tool_call"' not in text:
        warnings.append(f"{path} is not the c5t scope extension")
        return HookState("missing", None, tuple(warnings))
    return HookState("installed", str(path), tuple(warnings))
