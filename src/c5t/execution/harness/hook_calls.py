"""Turns each harness's PreToolUse input (Codex, Antigravity, Pi) into one c5t.hook.call.v1.

One shape for the c5t scope hook, whatever tool sent the call: harness, tool, kind (exec,
write, read, net, mcp, other), command, paths, cwd, session, model. An input this file does
not know raises, and the shim turns that into a deny.
"""

from __future__ import annotations

import re
from typing import Any

SCHEMA = "c5t.hook.call.v1"
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.M)
PATH_KEY = re.compile(r"(path|file|dir|target|uri)", re.IGNORECASE)
AGY_KINDS = (
    (re.compile(r"run_command|shell|terminal", re.I), "exec"),
    (re.compile(r"write|edit|replace|create|delete|move|rename|patch", re.I), "write"),
    (re.compile(r"url|browser|fetch|web", re.I), "net"),
    (re.compile(r"read|view|list|grep|search|find|glob", re.I), "read"),
)


def normalize(harness: str, payload: dict[str, Any]) -> dict[str, Any]:
    if harness == "codex":
        call = _codex(payload)
    elif harness == "agy":
        call = _agy(payload)
    elif harness == "pi":
        call = _pi(payload)
    else:
        raise ValueError(f"unknown harness {harness!r}")
    return {"schema": SCHEMA, "harness": harness, **call}


def _codex(p: dict[str, Any]) -> dict[str, Any]:
    tool = str(p.get("tool_name") or "")
    raw = p.get("tool_input")
    tin: dict[str, Any] = raw if isinstance(raw, dict) else {}
    command, paths, kind = None, _paths_in(tin), "other"
    if tool == "Bash":
        kind, command = "exec", str(tin.get("command", ""))
    elif tool in ("apply_patch", "Edit", "Write"):
        kind = "write"
        patch = tin.get("input") or tin.get("patch") or tin.get("command") or ""
        paths += PATCH_PATH.findall(str(patch))
    elif tool.startswith("mcp__"):
        kind = "mcp"
    return {
        "event": p.get("hook_event_name"),
        "tool": tool,
        "kind": kind,
        "command": command,
        "paths": sorted(set(paths)),
        "cwd": p.get("cwd"),
        "session_id": p.get("session_id"),
        "model": p.get("model"),
    }


def _agy(p: dict[str, Any]) -> dict[str, Any]:
    raw = p.get("toolCall")
    call: dict[str, Any] = raw if isinstance(raw, dict) else {}
    tool = str(call.get("name") or "")
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    kind = (
        "mcp"
        if tool.startswith("mcp")
        else next((k for rx, k in AGY_KINDS if rx.search(tool)), "other")
    )
    command = args.get("CommandLine") if kind == "exec" else None
    return {
        "event": p.get("hookEventName"),
        "tool": tool,
        "kind": kind,
        "command": str(command) if command is not None else None,
        "paths": sorted(set(_paths_in(args))),
        "cwd": p.get("cwd"),
        "session_id": p.get("conversationId"),
        "model": p.get("modelName"),
    }


PI_KINDS = {
    "bash": "exec",
    "powershell": "exec",
    "write": "write",
    "edit": "write",
    "read": "read",
    "grep": "read",
    "find": "read",
    "ls": "read",
}


def _pi(p: dict[str, Any]) -> dict[str, Any]:
    """What the c5t Pi extension sends: Pi's tool_call event plus cwd, session and model."""
    tool = str(p.get("toolName") or "")
    raw = p.get("input")
    tin: dict[str, Any] = raw if isinstance(raw, dict) else {}
    kind = "mcp" if tool.startswith("mcp") else PI_KINDS.get(tool, "other")
    command = tin.get("command") if kind == "exec" else None
    return {
        "event": p.get("event"),
        "tool": tool,
        "kind": kind,
        "command": str(command) if command is not None else None,
        "paths": sorted(set(_paths_in(tin))),
        "cwd": p.get("cwd"),
        "session_id": p.get("sessionId"),
        "model": p.get("model"),
        "parent_call": p.get("parentToolCallId"),
    }


def _paths_in(args: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key, value in args.items():
        if not PATH_KEY.search(str(key)):
            continue
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, list):
            out += [v for v in value if isinstance(v, str)]
    return out
