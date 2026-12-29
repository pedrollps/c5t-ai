"""Caps one child run on Linux like a Windows Job Object: memory, tasks, CPU time, whole tree.

The rlimits always apply (CPU seconds have no cgroup cap); the scope adds the tree-wide ones.
Two ways, best first:
- systemd scope (`systemd-run --user --scope`): a cgroup with MemoryMax, MemorySwapMax=0 and
  TasksMax for the whole tree, even children that start their own session; stopping the unit
  kills them all. Needs the user's systemd manager, which Pop has; no sudo.
- rlimits (setrlimit in the child): CPU seconds, file size, open files and no core dumps, per
  process; the tree is killed through its process group. Memory per process only on request,
  because Node-based CLIs reserve far more address space than they use.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

if sys.platform == "linux":
    import resource


@dataclass(frozen=True)
class Limits:
    memory_bytes: int = 0  # 0 = no cap
    tasks: int = 0  # processes and threads in the tree (Job Object ActiveProcessLimit)
    cpu_seconds: int = 0
    file_bytes: int = 0  # largest file the run may write
    open_files: int = 0
    address_space: bool = False  # rlimit way only: also cap RLIMIT_AS at memory_bytes

    def as_dict(self) -> dict[str, int | bool]:
        return dict(self.__dict__)


def parse_size(text: str) -> int:
    """'8G', '512M', '64k' or plain bytes; '' or '0' = 0."""
    text = text.strip().upper().removesuffix("B")
    scale = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
    if text and text[-1] in scale:
        return int(float(text[:-1]) * scale[text[-1]])
    return int(text or 0)


def systemd_ready(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> bool:
    """True when systemd-run exists and the user's systemd manager answers."""
    if not (shutil.which("systemd-run") and shutil.which("systemctl")):
        return False
    try:
        done = run(["systemctl", "--user", "show-environment"], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def unit_name() -> str:
    return f"c5t-run-{uuid.uuid4().hex[:12]}"


def scope_argv(limits: Limits, unit: str, argv: Sequence[str]) -> list[str]:
    """systemd-run prefix that puts the whole run in one capped scope."""
    out = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}"]
    if limits.memory_bytes:
        out += ["-p", f"MemoryMax={limits.memory_bytes}", "-p", "MemorySwapMax=0"]
    if limits.tasks:
        out += ["-p", f"TasksMax={limits.tasks}"]
    return [*out, "--", *argv]


def stop_scope(unit: str) -> None:
    """Kill everything left in the scope (Job Object KILL_ON_JOB_CLOSE)."""
    subprocess.run(
        ["systemctl", "--user", "kill", "--signal=SIGKILL", f"{unit}.scope"],
        capture_output=True,
        timeout=10,
        check=False,
    )


def rlimit_pairs(limits: Limits) -> list[tuple[int, int]]:
    """(resource, value) pairs the child sets on itself before exec."""
    pairs = [(resource.RLIMIT_CORE, 0)]
    if limits.cpu_seconds:
        pairs.append((resource.RLIMIT_CPU, limits.cpu_seconds))
    if limits.file_bytes:
        pairs.append((resource.RLIMIT_FSIZE, limits.file_bytes))
    if limits.open_files:
        pairs.append((resource.RLIMIT_NOFILE, limits.open_files))
    if limits.address_space and limits.memory_bytes:
        pairs.append((resource.RLIMIT_AS, limits.memory_bytes))
    return pairs


def apply_rlimits(limits: Limits) -> None:
    """Runs in the child between fork and exec; never raises above the hard limit."""
    for res, value in rlimit_pairs(limits):
        _soft, hard = resource.getrlimit(res)
        cap = value if hard == resource.RLIM_INFINITY else min(value, hard)
        resource.setrlimit(res, (cap, cap))
