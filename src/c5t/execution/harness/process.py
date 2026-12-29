"""Runs a vendor CLI with no shell: prompt on stdin, output to files, timeout kills the whole tree.

The child gets the parent's environment minus anything that looks like a key, so the tool
runs on the user's own sign-in (subscription), never on an API key that would bill per call.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from c5t.core.process import group_kwargs, kill_tree

SECRET_NAME = re.compile(r"(API_?KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.IGNORECASE)
# cmd.exe reads these inside a .cmd/.bat argv even without shell=True (the "BatBadBut" problem)
CMD_UNSAFE = re.compile(r'[\r\n"%^&|<>!]')
KEEP_ENV = frozenset({"PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC"})


@dataclass(frozen=True)
class Done:
    exit_code: int | None
    timed_out: bool
    latency_ms: int
    error: str = ""  # set when the process could not run at all


def find_exe(name_or_path: str) -> str | None:
    """Full path of the tool, or None. A path is used as given; a bare name is looked up."""
    if os.sep in name_or_path or (os.altsep and os.altsep in name_or_path):
        return name_or_path if Path(name_or_path).is_file() else None
    return shutil.which(name_or_path)


def child_env(extra: Mapping[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """Parent environment without secret-looking names; returns (env, names removed)."""
    env, removed = {}, []
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and name.upper() not in KEEP_ENV:
            removed.append(name)
        else:
            env[name] = value
    env.update(extra or {})
    return env, sorted(removed)


def argv_problem(argv: Sequence[str]) -> str:
    """On Windows a .cmd/.bat shim passes argv through cmd.exe: refuse risky characters."""
    if not argv[0].lower().endswith((".cmd", ".bat")):
        return ""
    bad = [a for a in argv[1:] if CMD_UNSAFE.search(a)]
    return f"unsafe argument for a .cmd launcher: {bad[0]!r}" if bad else ""


def run(
    argv: Sequence[str],
    *,
    stdin_text: str,
    cwd: Path,
    env: Mapping[str, str],
    stdout_path: Path,
    stderr_path: Path,
    timeout_s: float,
) -> Done:
    problem = argv_problem(argv)
    if problem:
        return Done(None, False, 0, error=problem)
    started = time.monotonic()
    with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
        try:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv built by the bridge, no shell
                list(argv),
                cwd=cwd,
                env=dict(env),
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=err,
                **group_kwargs(),
            )
        except OSError as exc:
            return Done(None, False, _ms(started), error=f"could not start {argv[0]}: {exc}")
        try:
            proc.communicate(stdin_text.encode("utf-8"), timeout=timeout_s)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            return Done(None, True, _ms(started))
    return Done(proc.returncode, False, _ms(started))


def first_line(
    argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout_s: float = 20
) -> str:
    """First stdout line of a short command (a version or status probe); '' if it failed."""
    if argv_problem(argv):
        return ""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    lines = done.stdout.strip().splitlines()
    return lines[0].strip() if done.returncode == 0 and lines else ""


def exit_code(argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout_s: float = 20) -> int:
    """Exit code of a short status command; -1 if it could not run."""
    if argv_problem(argv):
        return -1
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return -1
    return done.returncode


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
