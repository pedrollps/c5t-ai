"""Reads the list of c5t tools offered to Code Mode, and runs one with its JSON arguments."""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path

from c5t.core import caps

NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MAX_OUTPUT = 200_000  # characters returned to the sandbox per call


class ToolError(ValueError):
    """A tools file entry is wrong, or a call can't be made."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    argv: tuple[str, ...]
    schema: dict = field(default_factory=dict)
    stdin: bool = True  # send the arguments as JSON on stdin (the packs' `--input -`)
    pythonpath: tuple[str, ...] = ()
    timeout_s: float = 120.0


def load(path: Path | None = None) -> list[Tool]:
    """The tools, from tools.toml (or another file of the same shape). Names must be unique."""
    text = (
        path.read_text("utf-8")
        if path
        else resources.files(__package__).joinpath("tools.toml").read_text("utf-8")
    )
    out = []
    for raw in tomllib.loads(text).get("tool", []):
        if not NAME.match(raw.get("name", "")):
            raise ToolError(f"tool name {raw.get('name')!r} must be lowercase letters, digits or _")
        schema = raw.get("schema") or {"type": "object", "properties": {}}
        out.append(
            Tool(
                raw["name"],
                raw["description"],
                tuple(raw["argv"]),
                schema,
                raw.get("stdin", True),
                tuple(raw.get("pythonpath", [])),
                float(raw.get("timeout_s", 120)),
            )
        )
    if len({t.name for t in out}) != len(out):
        raise ToolError("two tools share a name")
    return out


def _env(tool: Tool, root: Path) -> dict[str, str]:
    env = dict(os.environ)
    if tool.pythonpath:
        paths = [str((root / p).resolve()) for p in tool.pythonpath]
        env["PYTHONPATH"] = os.pathsep.join(
            paths + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])
        )
    return env


def _capped(tool: Tool, arguments: dict, root: Path) -> caps.Capped | dict:
    """The tool's run under the agent-code caps, or {"error": ...} when it didn't finish."""
    argv = [sys.executable if a == "{python}" else a for a in tool.argv]
    limit = replace(caps.caps_for("agent-code"), wall_s=tool.timeout_s)
    stdin = json.dumps(arguments) if tool.stdin else None
    try:
        done = caps.run("agent-code", argv, stdin=stdin, cwd=root, env=_env(tool, root), caps=limit)
    except OSError as exc:
        return {"error": f"{tool.name} could not start: {exc}"}
    if done.cap.startswith("time cap"):
        return {"error": f"{tool.name} took longer than {tool.timeout_s:g} s"}
    if done.cap:
        return {"error": f"{tool.name} was stopped by a cap: {done.cap}"}
    return done


def call(tool: Tool, arguments: dict, root: Path) -> dict:
    """Run the tool in `root` and return its JSON answer, or {"error": ...} that says why not."""
    done = _capped(tool, arguments, root)
    if isinstance(done, dict):
        return done
    text = done.stdout.strip()[:MAX_OUTPUT]
    try:
        answer = json.loads(text)
    except ValueError:
        tail = (done.stderr or text).strip().splitlines()[-1:] or ["no output"]
        return {"error": f"{tool.name} gave no JSON (exit {done.returncode}): {tail[0][:300]}"}
    return answer if isinstance(answer, dict) else {"result": answer}
