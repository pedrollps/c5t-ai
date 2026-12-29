"""Finds ngspice and kicad-cli (C5T_NGSPICE / C5T_KICAD_CLI first) and runs them with no shell."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .result import RunError, ToolMissingError

ENV = {"ngspice": "C5T_NGSPICE", "kicad-cli": "C5T_KICAD_CLI"}


def find(name: str) -> str:
    found = os.environ.get(ENV[name]) or shutil.which(name)
    if not found:
        raise ToolMissingError(f"tool_missing: {name} not found (set {ENV[name]} or PATH)")
    return found


def run(argv: list[str], cwd: Path, timeout_s: float) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603 - argv built here, no shell
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RunError(f"{Path(argv[0]).name} timed out after {timeout_s} s") from exc
    except OSError as exc:
        raise RunError(f"could not start {argv[0]}: {exc}") from exc


def version(name: str) -> str:
    flag = "--version"
    try:
        done = run([find(name), flag], Path.cwd(), 20)
    except (ToolMissingError, RunError):
        return ""
    text = done.stdout + done.stderr
    return next(
        (ln.strip("* ").strip() for ln in text.splitlines() if any(c.isdigit() for c in ln)), ""
    )
