"""Runs another machine's read-only command for the plan stage (argv, no shell, own folder).

The plan stage never imports another machine. It runs that machine's command line, the same
one the owner would type, and keeps what it printed. Only commands that read are on the list:
search (find, check), the code and book index, memory (lookup, context) and the
verification packs' checks, which print one result and change nothing of the owner's. Anything
that writes (execution, adding to memory, a decision) is refused here: it waits for the
plan and its OK. Each call runs inside its own folder under the stage, so a file a tool
leaves behind lands there and not in the worktree.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from c5t.core import caps
from c5t.core.hashing import sha256_bytes

from .errors import DecisionsError

KEEP_BYTES = 200_000


@dataclass(frozen=True)
class Tool:
    """One machine command: its module, the subcommands that only read, options with values."""

    machine: str
    module: str
    reads: tuple[str, ...] = ()
    check_prefix: str = ""
    value_options: tuple[str, ...] = ("--input", "--config")
    any_check: bool = False  # c5t-check: any check id of any pack


def _check(pack: str, module: str) -> Tool:
    return Tool("verification", module, check_prefix=f"{pack}.")


TOOLS: dict[str, Tool] = {
    "c5t-check": Tool("verification", "c5t.verification.checkrun", any_check=True),
    "c5t-search": Tool("search", "c5t.search.sources", ("find", "check", "web")),
    "c5t-index": Tool("search", "c5t.search.index", ("find", "stale", "map")),
    "c5t-book": Tool("search", "c5t.search.book", ("find", "where")),
    "c5t-memory": Tool("memory", "c5t.memory.store", ("lookup", "context", "find", "attend")),
    "c5t-session": Tool("memory", "c5t.memory.store.session_cli", ("history", "check")),
    "c5t-model-check": _check("model", "c5t.verification.packs.model.cli"),
    "c5t-data-check": _check("data", "c5t.verification.packs.data.cli"),
    "c5t-optimization-check": _check("optimization", "c5t.verification.packs.optimization.cli"),
    "c5t-control-check": _check("control", "c5t.verification.packs.control.options"),
    "c5t-circuit-check": _check("circuit", "c5t.verification.packs.circuit"),
    "c5t-field-check": _check("field", "c5t.verification.packs.field"),
    "c5t-firmware-check": _check("firmware", "c5t.verification.packs.firmware"),
    "c5t-ecvt-check": _check("ecvt", "c5t.verification.packs.ecvt"),
    "c5t-sense-check": _check("sense", "c5t.verification.packs.sense"),
    "c5t-reason-check": _check("reason", "c5t.verification.packs.reason"),
}

# What execution may run once the plan is approved: the workflows that chain the machines.
RUNS: dict[str, Tool] = {
    "c5t-flows": Tool("flows", "c5t.flows", ("start", "resume", "answer", "status"), ("--run",)),
}


PATH_OPTIONS = ("--input", "--config", "--run", "--root", "--path")


def absolute(argv: list[str], base: Path | None = None) -> list[str]:
    """``argv`` with each path option's relative value made absolute from where the owner typed it.

    Calls run inside their own folder under the stage, so a relative ``--input x.json`` would
    otherwise be read from there. ``--path NAME=VALUE`` keeps its name. ``-`` (stdin) stays.
    """
    base = base or Path.cwd()
    out, after = list(argv), False
    for i, word in enumerate(argv):
        if after and word != "-":
            name, eq, value = word.partition("=") if argv[i - 1] == "--path" else ("", "", word)
            path = Path(value)
            fixed = value if path.is_absolute() else str((base / path).resolve())
            out[i] = f"{name}{eq}{fixed}"
        after = word in PATH_OPTIONS
    return out


def subcommand(tool: Tool, args: list[str]) -> str:
    """The first word that is neither an option nor an option's value."""
    skip = False
    for word in args:
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = word in tool.value_options
        else:
            return word
    return ""


def allowed(argv: list[str]) -> Tool:
    """The tool for ``argv`` when the call only reads; otherwise why it waits for the plan."""
    if not argv:
        raise DecisionsError("say which command to run")
    tool = TOOLS.get(argv[0])
    if tool is None:
        known = ", ".join(sorted(TOOLS))
        raise DecisionsError(f"{argv[0]} is not a read-only command here (known: {known})")
    word = subcommand(tool, argv[1:])
    ok = _reads(tool, word)
    if not word or not ok:
        reads = (
            "<pack>.<check>"
            if tool.any_check
            else (f"{tool.check_prefix}<check>" if tool.check_prefix else ", ".join(tool.reads))
        )
        raise DecisionsError(
            f"{argv[0]} {word or '(no subcommand)'} may write: it waits for the plan and its OK "
            f"(read-only here: {reads})"
        )
    return tool


def _reads(tool: Tool, word: str) -> bool:
    if tool.any_check:
        return "." in word
    return word.startswith(tool.check_prefix) if tool.check_prefix else word in tool.reads


def runnable(argv: list[str]) -> Tool:
    """The tool for an execution step (after the plan's OK), or why it is not one."""
    tool = RUNS.get(argv[0]) if argv else None
    if tool is None:
        raise DecisionsError(f"execution runs one of {sorted(RUNS)}")
    word = subcommand(tool, argv[1:])
    if word not in tool.reads:
        raise DecisionsError(f"{argv[0]} {word or '(nothing)'}: execution runs {tool.reads}")
    return tool


def kind(argv: list[str]) -> str:
    """Which caps a call runs under (core caps): the solver its check starts, else "check"."""
    word = argv[1] if len(argv) > 1 else ""
    for prefix, name in (("model.", "omc"), ("field.", "ccx"), ("lean.", "lean")):
        if word.startswith(prefix):
            return name
    return "check"


def run(argv: list[str], folder: Path, tool: Tool | None = None) -> dict[str, Any]:
    """Run one call inside ``folder`` under its caps (read-only unless an execution tool is given).

    A call a cap stopped (memory, CPU time, time on the clock) is INDETERMINATE with that
    reason: a stopped solver says nothing about the answer.
    """
    tool = tool or allowed(argv)
    folder.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", tool.module, *argv[1:]]
    try:
        done = caps.run(kind(argv), command, cwd=folder)
    except OSError as exc:
        return _record(argv, tool, None, b"", str(exc).encode())
    record = _record(argv, tool, done.returncode, done.stdout.encode(), done.stderr.encode())
    if done.cap:
        record |= {
            "status": "INDETERMINATE",
            "cap": done.cap,
            "stderr_tail": f"stopped by a cap: {done.cap}",
        }
    return record


def _record(
    argv: list[str], tool: Tool, code: int | None, out: bytes, err: bytes
) -> dict[str, Any]:
    text = out[:KEEP_BYTES].decode("utf-8", errors="replace")
    try:
        parsed: Any = json.loads(text)
    except ValueError:
        parsed = None
    return {
        "machine": tool.machine,
        "argv": argv,
        "exit": code,
        "stdout_sha256": sha256_bytes(out),
        "json": parsed,
        "text": None if parsed is not None else text,
        "stderr_tail": err[-2000:].decode("utf-8", errors="replace"),
        "status": _status(parsed),
    }


def _status(parsed: Any) -> str:
    """The verdict a check printed (PASS, FAIL, ...), or "" for a search or a lookup."""
    if isinstance(parsed, dict):
        value = parsed.get("status")
        if isinstance(value, str):
            return value
    return ""
