"""Run a solver or agent code under memory, CPU-time and wall-time caps; say when a cap stopped it.

The run goes through the c5t-cap launcher (Rust, ``core/rs``): on Windows a Job Object for the
whole process tree, on Linux and Pop rlimits and a systemd user scope. It writes why the run
ended. Without the launcher, Linux and Pop fall back to ``caps_posix`` (same caps in Python);
Windows refuses to run uncapped (OSError, like a missing tool). Defaults per kind are below;
``C5T_CAPS`` may name a TOML file that changes them, e.g.

    [omc]
    memory = "6G"
    cpu_s = 900

A run a cap stopped has ``cap`` set (its reason); callers report it as INDETERMINATE with that
reason, never as PASS or FAIL. Shared-memory arrays between processes: a watch item, not built.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

GIB = 1 << 30
ENV = "C5T_CAPS"
LABEL = {"time": "time", "cpu": "CPU time", "memory": "memory"}
BIN_ENV = "C5T_CAP_BIN"  # the launcher's path, when it is not next to this file or on PATH
MEMORY_WORDS = (
    "MemoryError",
    "Cannot allocate memory",
    "couldn't allocate memory",
    "bad_alloc",
    "out of memory",
    "std::bad_alloc",
)


@dataclass(frozen=True)
class Caps:
    memory_bytes: int = 0  # 0 = no cap
    cpu_s: float = 0.0  # CPU time of the whole tree
    wall_s: float = 0.0  # time on the clock


@dataclass(frozen=True)
class Capped:
    returncode: int
    stdout: str
    stderr: str
    cap: str = ""  # "" = ran to its end; else which cap stopped it


DEFAULTS: dict[str, Caps] = {
    "check": Caps(4 * GIB, 0, 300),  # any other check the plan stage runs (5 min, as before)
    "omc": Caps(4 * GIB, 600, 900),
    "z3": Caps(2 * GIB, 300, 600),
    "lean": Caps(4 * GIB, 600, 900),
    "ccx": Caps(4 * GIB, 900, 1200),
    "agent-code": Caps(2 * GIB, 120, 300),
    "worker": Caps(4 * GIB, 0, 2400),  # a coding CLI (Codex, agy): its own timeout comes first
    "llama-server": Caps(7 * GIB, 0, 0),  # memory only: a long answer is not a runaway
}


def parse_size(text: str | int) -> int:
    """'4G', '512M', '64k' or bytes."""
    if isinstance(text, int):
        return text
    text = text.strip().upper().removesuffix("B")
    scale = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30}
    return int(float(text[:-1]) * scale[text[-1]]) if text and text[-1] in scale else int(text or 0)


def caps_for(kind: str, env: Mapping[str, str] | None = None) -> Caps:
    """The caps for ``kind``: the default, changed by the C5T_CAPS file where it says so."""
    base = DEFAULTS.get(kind, Caps())
    path = (env if env is not None else os.environ).get(ENV, "")
    if not path:
        return base
    table = tomllib.loads(Path(path).read_text("utf-8")).get(kind, {})
    return replace(
        base,
        memory_bytes=parse_size(table.get("memory", base.memory_bytes)),
        cpu_s=float(table.get("cpu_s", base.cpu_s)),
        wall_s=float(table.get("wall_s", base.wall_s)),
    )


def launcher() -> str | None:
    """The c5t-cap launcher: C5T_CAP_BIN, the repo's own copy, or c5t-cap on PATH."""
    given = os.environ.get(BIN_ENV)
    if given:
        return given
    name = "c5t-cap-windows-x86_64.exe" if sys.platform == "win32" else "c5t-cap-linux-x86_64"
    here = Path(__file__).resolve().parent / "rs" / "dist" / name
    return str(here) if here.is_file() else shutil.which("c5t-cap")


def _cap(status: dict, caps: Caps, stderr: str) -> str:
    end, why = status.get("end", ""), status.get("why", "")
    if end in ("time", "cpu", "memory"):
        return f"{LABEL[end]} cap: {why}"
    if (
        end == "exit"
        and caps.memory_bytes
        and status.get("exit")
        and any(w in stderr for w in MEMORY_WORDS)
    ):  # a capped allocation failed and the program said so
        return "memory cap: an allocation failed under the cap"
    return ""


def _launch(binary: str, argv: list[str], caps: Caps, cwd, stdin, env) -> Capped:
    with tempfile.TemporaryDirectory(prefix="c5t-cap-") as tmp:
        status_file = Path(tmp) / "status.json"
        full = [
            binary,
            "--memory",
            str(caps.memory_bytes),
            "--cpu-s",
            str(caps.cpu_s),
            "--wall-s",
            str(caps.wall_s),
            "--status",
            str(status_file),
            "--",
            *argv,
        ]
        done = subprocess.run(  # noqa: S603 (our launcher, argv from the caller, no shell)
            full,
            cwd=cwd,
            input=stdin,
            env=dict(env) if env is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if not status_file.is_file():
            raise OSError(f"c5t-cap gave no status (exit {done.returncode}): {done.stderr[-300:]}")
        status = json.loads(status_file.read_text("utf-8"))
    if status.get("end") == "launcher":
        raise OSError(f"c5t-cap could not run it: {status.get('why', '')}")
    code = int(status.get("exit", done.returncode))
    return Capped(code, done.stdout, done.stderr, _cap(status, caps, done.stderr))


def run(
    kind: str,
    argv: Sequence[str],
    *,
    cwd: str | Path | None = None,
    stdin: str | None = None,
    env: Mapping[str, str] | None = None,
    caps: Caps | None = None,
) -> Capped:
    """Run ``argv`` to its end or until a cap stops it (OSError when it can't start)."""
    caps = caps or caps_for(kind)
    binary = launcher()
    if binary:
        return _launch(binary, list(argv), caps, cwd, stdin, env)
    if sys.platform == "win32":
        raise OSError("c5t-cap (the launcher that caps solver runs) is not installed")
    from c5t.core import caps_posix

    return caps_posix.run(list(argv), caps, cwd=cwd, stdin=stdin, env=env)
