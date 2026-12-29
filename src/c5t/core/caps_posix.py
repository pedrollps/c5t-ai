"""Linux and Pop side of caps: systemd user scope for memory when there is one, else rlimits.

CPU time is an rlimit on each process (SIGXCPU, then SIGKILL); memory is the scope's MemoryMax
for the whole tree (no swap), or RLIMIT_DATA per process without systemd; the wall clock kills
the whole process group. No sudo, no Docker.
"""

from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import threading
import uuid
from collections.abc import Mapping
from functools import cache
from pathlib import Path

from c5t.core.caps import MEMORY_WORDS, Capped, Caps


@cache
def scope_ready() -> bool:
    """True when systemd-run exists and the user's systemd manager answers."""
    if not (shutil.which("systemd-run") and shutil.which("systemctl")):
        return False
    try:
        done = subprocess.run(
            ["systemctl", "--user", "show-environment"],  # noqa: S607 (systemctl from PATH)
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _limits(caps: Caps, scoped: bool):
    def apply() -> None:
        pairs = [(resource.RLIMIT_CORE, 0)]
        if caps.cpu_s:
            pairs.append((resource.RLIMIT_CPU, max(1, int(caps.cpu_s))))
        if caps.memory_bytes and not scoped:
            pairs.append((resource.RLIMIT_DATA, caps.memory_bytes))
        for res, value in pairs:
            _soft, hard = resource.getrlimit(res)
            cap = value if hard == resource.RLIM_INFINITY else min(value, hard)
            resource.setrlimit(res, (cap, hard))

    return apply


def command(argv: list[str], caps: Caps, unit: str) -> list[str]:
    """The argv to start: inside a capped scope when memory is capped and systemd is there."""
    if not (caps.memory_bytes and scope_ready()):
        return argv
    mem = ["-p", f"MemoryMax={caps.memory_bytes}", "-p", "MemorySwapMax=0"]
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        f"--unit={unit}",
        *mem,
        "--",
        *argv,
    ]


def _read(stream, into: list[bytes]) -> None:
    into.append(stream.read())


def run(
    argv: list[str],
    caps: Caps,
    *,
    cwd: str | Path | None,
    stdin: str | None,
    env: Mapping[str, str] | None,
) -> Capped:
    unit = f"c5t-cap-{uuid.uuid4().hex[:12]}"
    full = command(argv, caps, unit)
    proc = subprocess.Popen(  # noqa: S603 (argv from the caller, no shell)
        full,
        cwd=cwd,
        env=dict(env) if env is not None else None,
        start_new_session=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=_limits(caps, full is not argv),
    )
    out: list[bytes] = []
    err: list[bytes] = []
    readers = [
        threading.Thread(target=_read, args=(s, b), daemon=True)
        for s, b in ((proc.stdout, out), (proc.stderr, err))
    ]
    for t in readers:
        t.start()
    if stdin is not None:
        proc.stdin.write(stdin.encode("utf-8"))
    proc.stdin.close()
    usage, timed_out = _wait(proc, caps.wall_s)
    if full is not argv:
        subprocess.run(  # noqa: S603 (fixed argv)
            ["systemctl", "--user", "kill", "--signal=SIGKILL", f"{unit}.scope"],  # noqa: S607
            capture_output=True,
            timeout=10,
            check=False,
        )
    for t in readers:
        t.join(10)
    text_out = b"".join(out).decode("utf-8", errors="replace")
    text_err = b"".join(err).decode("utf-8", errors="replace")
    code = proc.returncode
    return Capped(code, text_out, text_err, _which(caps, code, usage, text_err, timed_out))


def _wait(proc: subprocess.Popen, wall_s: float) -> tuple[resource.struct_rusage | None, bool]:
    """Reap the child with its own resource use; on the wall cap kill its whole group."""
    box: list = []
    waiter = threading.Thread(target=lambda: box.append(os.wait4(proc.pid, 0)), daemon=True)
    waiter.start()
    waiter.join(wall_s or None)
    timed_out = waiter.is_alive()
    if timed_out:
        os.killpg(proc.pid, signal.SIGKILL)
        waiter.join(10)
    if not box:
        return None, timed_out
    _pid, status, usage = box[0]
    proc.returncode = os.waitstatus_to_exitcode(status)
    return usage, timed_out


def _cpu_hit(caps: Caps, code: int, cpu: float) -> bool:
    return bool(caps.cpu_s) and (
        code == -signal.SIGXCPU or (code == -signal.SIGKILL and cpu >= caps.cpu_s)
    )


def _memory_hit(caps: Caps, code: int, peak: int, err: str) -> bool:
    if not caps.memory_bytes or code == 0:
        return False
    words = any(w in err for w in MEMORY_WORDS)
    return code == -signal.SIGKILL or peak >= 0.8 * caps.memory_bytes or words


def _which(caps: Caps, code: int, usage, err: str, timed_out: bool) -> str:
    if timed_out:
        return f"time cap: stopped after {caps.wall_s:g} s on the clock"
    cpu = (usage.ru_utime + usage.ru_stime) if usage else 0.0
    if _cpu_hit(caps, code, cpu):
        return f"CPU time cap: stopped after {caps.cpu_s:g} s of CPU"
    if _memory_hit(caps, code, (usage.ru_maxrss * 1024) if usage else 0, err):
        return f"memory cap: stopped at {caps.memory_bytes / (1 << 30):g} GiB"
    return ""
