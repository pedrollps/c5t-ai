"""Runs Lean on a proof text through lake (``lake env lean``) or through LeanInteract's REPL.

Both backends return the same LeanRun (messages and version), so the checks don't care
which one ran. ``auto`` picks LeanInteract when it is installed, else plain lake.
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from c5t.core import caps

from .result import BadInputError, LeanTimeoutError, LeanToolError, ToolMissingError

MSG_RE = re.compile(r"^.*?:\d+:\d+: (error|warning|info)(?:\([^)]*\))?: ", re.MULTILINE)
BACKENDS = ("auto", "lake", "leaninteract")


@dataclass(frozen=True)
class Message:
    severity: str
    text: str


@dataclass(frozen=True)
class LeanRun:
    """What one Lean run printed, which backend ran it and the Lean version."""

    messages: tuple[Message, ...]
    backend: str
    lean_version: str

    def errors(self) -> list[str]:
        return [m.text for m in self.messages if m.severity == "error"]

    def all_text(self) -> str:
        return "\n".join(m.text for m in self.messages)


class Backend(Protocol):
    name: str

    def run(self, project: Path, source: str, timeout_s: float) -> LeanRun: ...


def find_lake() -> str:
    """The lake binary: env C5T_LAKE, else lake on PATH, else elan's default place."""
    elan_bin = Path.home() / ".elan" / "bin"
    candidates = [os.environ.get("C5T_LAKE"), shutil.which("lake")]
    candidates += [str(elan_bin / "lake"), str(elan_bin / "lake.exe")]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    raise ToolMissingError("lake not found (install elan, then the toolchain in proofs/)")


def parse_output(text: str, returncode: int) -> tuple[Message, ...]:
    """Split ``lean`` output into messages; text before the first prefix is kept as info."""
    starts = list(MSG_RE.finditer(text))
    msgs: list[Message] = []
    head = text[: starts[0].start()] if starts else text
    if head.strip():
        msgs.append(Message("info", head.strip()))
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        msgs.append(Message(m.group(1), text[m.start() : end].strip()))
    if returncode != 0 and not any(m.severity == "error" for m in msgs):
        msgs.append(Message("error", f"lean exited with code {returncode}"))
    return tuple(msgs)


def _run(argv: list[str], cwd: Path, timeout_s: float) -> subprocess.CompletedProcess:
    """Lean under its memory and CPU caps (c5t-cap), with ``timeout_s`` on the clock."""
    try:
        done = caps.run(
            "lean", argv, cwd=cwd, caps=replace(caps.caps_for("lean"), wall_s=timeout_s)
        )
    except OSError as exc:
        raise ToolMissingError(f"cannot run {argv[0]}: {exc}") from exc
    if done.cap.startswith("time cap"):
        raise LeanTimeoutError(f"lean took longer than {timeout_s} s")
    if done.cap:
        raise LeanTimeoutError(f"lean was stopped by a cap: {done.cap}")
    return subprocess.CompletedProcess(argv, done.returncode, done.stdout, done.stderr)


def _gist(out: subprocess.CompletedProcess) -> str:
    """The most telling line of a failed run: the first one naming an error, else the last."""
    lines = [ln for ln in (out.stderr + out.stdout).splitlines() if ln.strip()] or ["no output"]
    return next((ln for ln in lines if "error" in ln.lower()), lines[-1]).strip()


def require_mathlib(project: Path) -> None:
    """Mathlib must be fetched into the project, or every import fails like a broken proof."""
    if not (Path(project) / ".lake" / "packages" / "mathlib").is_dir():
        raise ToolMissingError(
            f"Mathlib is not fetched in {project} (run: lake exe cache get, then lake build)"
        )


class LakeBackend:
    """``lake env lean <file>`` run in the Lake project, so Mathlib's built files are found."""

    name = "lake"

    def __init__(self, lake: str | None = None) -> None:
        self.lake = lake or find_lake()

    def version(self, project: Path) -> str:
        """Lean's version; a toolchain that elan cannot start counts as missing."""
        out = _run([self.lake, "env", "lean", "--version"], project, 300)
        if out.returncode != 0 or not out.stdout.strip():
            raise ToolMissingError(f"the pinned Lean toolchain does not start: {_gist(out)}")
        return out.stdout.strip()

    def run(self, project: Path, source: str, timeout_s: float) -> LeanRun:
        version = self.version(project)
        require_mathlib(project)
        with tempfile.TemporaryDirectory(prefix="c5t-lean-") as tmp:
            path = Path(tmp) / "Check.lean"
            path.write_text(source, encoding="utf-8", newline="\n")
            out = _run([self.lake, "env", "lean", str(path)], project, timeout_s)
        messages = parse_output(out.stdout + out.stderr, out.returncode)
        return LeanRun(messages, self.name, version)


def _import_lean_interact():
    try:
        return importlib.import_module("lean_interact")
    except ImportError as exc:
        raise ToolMissingError("LeanInteract is not installed (pip install lean-interact)") from exc


class LeanInteractBackend:
    """LeanInteract's REPL on the local Lake project (the plan's planned runner)."""

    name = "leaninteract"

    def __init__(self) -> None:
        self.li = _import_lean_interact()
        self.lake = LakeBackend()

    def _server(self, project: Path):
        li = self.li
        if path := os.environ.get("C5T_LEAN_REPL"):
            local = li.LocalProject(
                directory=str(project), lake_path=self.lake.lake, auto_build=False
            )
            config = li.LeanREPLConfig(project=local, local_repl_path=path, build_repl=False)
            return li.LeanServer(config)
        local = li.LocalProject(directory=str(project), lake_path=self.lake.lake)
        return li.LeanServer(li.LeanREPLConfig(project=local))

    def run(self, project: Path, source: str, timeout_s: float) -> LeanRun:
        li = self.li
        version = self.lake.version(project)
        require_mathlib(project)
        try:
            resp = self._server(project).run(li.Command(cmd=source), timeout=timeout_s)
        except TimeoutError as exc:
            raise LeanTimeoutError(f"LeanInteract took longer than {timeout_s} s") from exc
        except (RuntimeError, OSError, ValueError) as exc:
            raise LeanToolError(f"LeanInteract failed: {exc}") from exc
        error = (
            getattr(li, "LeanError", None)
            or importlib.import_module("lean_interact.interface").LeanError
        )
        if isinstance(resp, error):
            messages = (Message("error", resp.message or "LeanInteract error"),)
        else:
            messages = tuple(Message(m.severity, m.data) for m in resp.messages)
        return LeanRun(messages, self.name, version)


def select(name: str) -> Backend:
    """Build the named backend; ``auto`` prefers LeanInteract, then lake."""
    if name == "lake":
        return LakeBackend()
    if name == "leaninteract":
        return LeanInteractBackend()
    if name == "auto":
        try:
            return LeanInteractBackend()
        except ToolMissingError:
            return LakeBackend()
    raise BadInputError(f"backend must be one of {BACKENDS}, got {name!r}")
