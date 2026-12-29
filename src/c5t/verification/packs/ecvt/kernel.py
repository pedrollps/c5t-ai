"""Runs the eCVT kernel as it is, as a program: locked files checked, {seed} and {out} filled in."""

from __future__ import annotations

import subprocess  # noqa: S404 - runs the kernel command from the input, never a shell
import sys
from pathlib import Path

from c5t.core.locked import mismatch

from .result import RunError, ToolMissingError


def command(spec: dict, seed: int, out: Path) -> list[str]:
    """The kernel's argv. A first word of "python" means the Python running this check."""
    argv = [str(a).format(seed=seed, out=out) for a in spec["argv"]]
    if argv and argv[0] == "python":
        argv[0] = sys.executable
    return argv


def _check_locks(base: Path, locked: dict[str, str]) -> None:
    for rel, lock in locked.items():
        path = base / rel
        if not path.is_file():
            raise ToolMissingError(f"tool_missing: kernel file {rel} not found")
        problem = mismatch(path, lock)
        if problem:
            raise RunError(f"locked kernel file changed: {problem}")


def run(spec: dict, base: Path, seed: int, out: Path) -> None:
    """Run the kernel once into `out`. Raises when a locked file changed or the run fails.

    Paths in the spec are relative to its "cwd" (itself relative to the input's folder).
    """
    base = (base / spec.get("cwd", ".")).resolve()
    _check_locks(base, spec.get("locked") or {})
    argv = command(spec, seed, out)
    try:
        done = subprocess.run(  # noqa: S603 - argv from the locked input, no shell
            argv,
            cwd=base,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=float(spec.get("timeout_s", 120)),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RunError("the kernel timed out") from exc
    except OSError as exc:
        raise ToolMissingError(f"tool_missing: could not start the kernel: {exc}") from exc
    if done.returncode != 0 or not out.is_file():
        tail = (done.stderr or "").strip().splitlines()[-1:] or ["no output file"]
        raise RunError(f"the kernel failed (exit {done.returncode}): {tail[0][:200]}")
