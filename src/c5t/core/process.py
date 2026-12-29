"""Resolve explicit local tool argument vectors and enforce shell-free child creation."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path


def _executable(name: str, cwd: str | Path | None) -> str:
    """Keep explicit paths, resolving bare names only on absolute PATH entries."""
    if not name or "\0" in name:
        raise ValueError("invalid tool name")
    if os.path.isabs(name):
        return name
    if os.path.dirname(name):
        return os.path.abspath(os.path.join(cwd or os.getcwd(), name))
    for directory in os.get_exec_path():
        if os.path.isabs(directory):
            found = shutil.which(os.path.join(directory, name))
            if found and os.path.isabs(found):
                return found
    raise FileNotFoundError(f"tool not found on absolute PATH: {name}")


def _checked(argv, options):
    if not isinstance(argv, (list, tuple)) or not argv:
        raise ValueError("expected a nonempty argv sequence")
    if {"shell", "executable", "args", "preexec_fn"} & options.keys():
        raise ValueError("cannot override process execution policy")
    args = [os.fsdecode(part) for part in argv]
    args[0] = _executable(args[0], options.get("cwd"))
    if os.name == "nt" and Path(args[0]).suffix.casefold() in {".cmd", ".bat"}:
        raise ValueError("implicit batch execution is not allowed")
    return args


def run_tool(argv, **options):
    """Run an authorized local command. Callers remain responsible for tool selection."""
    args = _checked(argv, options)
    return subprocess.run(args, shell=False, **options)  # noqa: S603 - validated argv


def start_tool(argv, **options):
    """Start a validated child while retaining the caller's containment and timeout logic."""
    args = _checked(argv, options)
    return subprocess.Popen(args, shell=False, **options)  # noqa: S603 - validated argv


def group_kwargs() -> dict[str, object]:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            tool = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32/taskkill.exe"
            if not tool.is_absolute():
                raise OSError("invalid Windows system root")
            run_tool(
                [str(tool), "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
                check=True,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        proc.kill()
    proc.wait()


def capture_tool(argv, *, cwd=None, timeout, env=None):
    """Terminate the entire CLI process group on timeout, including venv children."""
    with start_tool(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        **group_kwargs(),
    ) as child:
        try:
            stdout, stderr = child.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(child)
            raise
        return subprocess.CompletedProcess(argv, child.returncode, stdout, stderr)
