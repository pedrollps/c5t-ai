"""Finds and renders the hook entries that route a tool's PreToolUse calls to the c5t hook shim.

Nothing here writes a hook file: installing one is a step on the owner's PC, with their yes. The
bridges only check that the entry is there, and `c5t-harness hook-config` prints it.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

MARKER = "c5t-hook-shim"
CATCH_ALL = frozenset({"", "*", ".*"})


def shim_command(shim: str, harness: str, hook_argv: Sequence[str]) -> str:
    """One command line: shim --harness NAME -- <c5t hook argv>, quoted for this OS."""
    argv = [shim, "--harness", harness, "--", *hook_argv]
    if sys.platform == "win32":
        return subprocess.list2cmdline(argv)
    return shlex.join(argv)


def has_shim(path: Path) -> bool:
    """True when the file has a catch-all PreToolUse group whose command runs the shim."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return False
    for groups in _pre_tool_use_lists(data):
        for group in groups:
            if _catch_all(group) and any(
                MARKER in str(h.get("command", "")) for h in _handlers(group)
            ):
                return True
    return False


def first_with_shim(paths: Sequence[Path]) -> Path | None:
    return next((p for p in paths if p.is_file() and has_shim(p)), None)


def _pre_tool_use_lists(node: Any) -> Iterator[list[Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "PreToolUse" and isinstance(value, list):
                yield value
            else:
                yield from _pre_tool_use_lists(value)
    elif isinstance(node, list):
        for item in node:
            yield from _pre_tool_use_lists(item)


def _catch_all(group: Any) -> bool:
    return isinstance(group, dict) and str(group.get("matcher", "")) in CATCH_ALL


def _handlers(group: dict[str, Any]) -> list[dict[str, Any]]:
    hooks = group.get("hooks", [])
    return [h for h in hooks if isinstance(h, dict)] if isinstance(hooks, list) else []
