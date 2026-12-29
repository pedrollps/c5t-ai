"""Wraps a command in bubblewrap: it writes only the worktree, its tool home and a fresh /tmp."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

# Read-only system; sign-in folders the CLI itself needs stay writable, everything else in the
# home is read-only. The scope hook still decides which paths the agent's tool calls may touch.


def bwrap_path() -> str | None:
    return shutil.which("bwrap")


def bwrap_works(bwrap: str) -> bool:
    """Pop may block unprivileged user namespaces (AppArmor): try once before relying on it."""
    try:
        done = subprocess.run(
            [bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--", "true"],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def bwrap_argv(
    bwrap: str,
    argv: Sequence[str],
    worktree: Path,
    writable: Sequence[Path] = (),
    hide: Sequence[Path] = (),
    share_net: bool = True,
) -> list[str]:
    """bubblewrap prefix: / read-only, worktree and `writable` read-write, `hide` emptied."""
    out = [bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    for folder in (worktree, *writable):
        out += ["--bind", str(folder), str(folder)]
    for folder in hide:
        out += ["--tmpfs", str(folder)]
    out += ["--unshare-pid", "--unshare-ipc", "--die-with-parent", "--new-session"]
    if not share_net:
        out.append("--unshare-net")
    return [*out, "--chdir", str(worktree), "--", *argv]
