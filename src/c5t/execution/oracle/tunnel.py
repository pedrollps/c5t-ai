"""Builds and keeps up the SSH tunnel: each service's VM port appears on the PC's loopback only."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from c5t.execution.oracle.settings import Settings


def system_ssh() -> str:
    """The OS's own ssh, never one found on PATH (a planted ssh.exe could take the key)."""
    if os.environ.get("C5T_SSH"):
        return os.environ["C5T_SSH"]
    root = os.environ.get("SYSTEMROOT", r"C:\Windows")  # Windows env names ignore case
    for candidate in (Path(root) / "System32" / "OpenSSH" / "ssh.exe", Path("/usr/bin/ssh")):
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError("no system ssh found (Windows OpenSSH client or /usr/bin/ssh)")


def argv(settings: Settings, ssh: str) -> list[str]:
    cmd = [
        ssh,
        "-N",
        "-T",
        "-p",
        str(settings.ssh_port),
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
    ]
    for s in settings.services:
        cmd += ["-L", f"127.0.0.1:{s.local_port}:127.0.0.1:{s.remote_port}"]
    return [*cmd, "--", settings.host]


def keep_up(
    cmd: list[str],
    tries: int = 0,
    sleep: Callable[[float], None] = time.sleep,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> int:
    """Runs the tunnel and starts it again when it drops, waiting longer each time (cap 5 min).

    tries = 0 keeps going until stopped; the last exit code is returned otherwise.
    """
    wait, attempt, code = 5.0, 0, 0
    while tries == 0 or attempt < tries:
        attempt += 1
        started = time.monotonic()
        code = run(cmd, check=False).returncode
        if time.monotonic() - started > 300:
            wait = 5.0
        if tries and attempt >= tries:
            break
        sleep(wait)
        wait = min(wait * 2, 300.0)
    return code
