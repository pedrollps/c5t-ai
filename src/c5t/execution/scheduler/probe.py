"""Measure the machine: GPU memory (nvidia-smi), system RAM and CPU count. Nothing is assumed.

A value that can't be read is None, and the plan then refuses to guess (it says what to
measure). On Windows RAM comes from GlobalMemoryStatusEx, on Linux from /proc/meminfo.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

QUERY = "--query-gpu=name,memory.total,memory.used --format=csv,noheader,nounits"


@dataclass(frozen=True)
class Machine:
    gpu: str | None
    vram_total_mib: int | None
    vram_used_mib: int | None
    ram_total_mib: int | None
    ram_free_mib: int | None
    cpus: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_smi(line: str) -> tuple[str, int, int] | None:
    """One nvidia-smi CSV line: name, total MiB, used MiB."""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) != 3:
        return None
    try:
        return parts[0], int(float(parts[1])), int(float(parts[2]))
    except ValueError:
        return None


def gpu() -> tuple[str, int, int] | None:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        out = subprocess.run(  # noqa: S603 (fixed arguments, found on PATH)
            [smi, *QUERY.split()], capture_output=True, text=True, timeout=10, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [x for x in out.splitlines() if x.strip()]
    return parse_smi(lines[0]) if lines else None


def parse_meminfo(text: str) -> tuple[int, int] | None:
    """MemTotal and MemAvailable from /proc/meminfo, in MiB."""
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            values[key] = int(rest.split()[0]) // 1024
    if len(values) != 2:
        return None
    return values["MemTotal"], values["MemAvailable"]


def ram() -> tuple[int, int] | None:
    if sys.platform == "win32":
        return _ram_windows()
    try:
        return parse_meminfo(Path("/proc/meminfo").read_text())
    except OSError:
        return None


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _ram_windows() -> tuple[int, int] | None:
    status = _MemoryStatus(dwLength=ctypes.sizeof(_MemoryStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    mib = 1024 * 1024
    return status.ullTotalPhys // mib, status.ullAvailPhys // mib


def machine() -> Machine:
    g, r = gpu(), ram()
    return Machine(
        gpu=g[0] if g else None,
        vram_total_mib=g[1] if g else None,
        vram_used_mib=g[2] if g else None,
        ram_total_mib=r[0] if r else None,
        ram_free_mib=r[1] if r else None,
        cpus=os.cpu_count() or 1,
    )
