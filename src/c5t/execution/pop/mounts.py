"""Which filesystem a path is on, and whether Windows shares that disk (then c5t refuses it)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

MOUNTINFO = Path("/proc/self/mountinfo")
# Disks Windows also writes (C: is ntfs3 on the owner's Pop) or network shares: no worktree, hook or
# lock file lives there, because Windows-side tools could change them under the judge.
SHARED_TYPES = frozenset(
    {"ntfs", "ntfs3", "fuseblk", "vfat", "exfat", "msdos", "9p", "drvfs", "cifs", "smb3", "smbfs"}
)


@dataclass(frozen=True)
class Mount:
    point: str
    fstype: str
    source: str


def _unescape(field: str) -> str:
    """mountinfo writes space, tab, newline and backslash as octal escapes (\\040 ...)."""
    out, i = [], 0
    while i < len(field):
        if field[i] == "\\" and field[i + 1 : i + 4].isdigit():
            out.append(chr(int(field[i + 1 : i + 4], 8)))
            i += 4
        else:
            out.append(field[i])
            i += 1
    return "".join(out)


def parse(text: str) -> list[Mount]:
    """Mounts from mountinfo text: field 5 is the point; after ' - ' come type and source."""
    mounts = []
    for line in text.splitlines():
        left, sep, right = line.partition(" - ")
        fields, tail = left.split(), right.split()
        if not sep or len(fields) < 5 or len(tail) < 2:
            continue
        mounts.append(Mount(_unescape(fields[4]), tail[0], _unescape(tail[1])))
    return mounts


def read_mounts(path: Path = MOUNTINFO) -> list[Mount]:
    try:
        return parse(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return []


def _mount_path(path: Path) -> str:
    # Convert the local drive prefix when evaluating Linux mountinfo on Windows.
    full = Path(os.path.realpath(path))
    return full.as_posix().removeprefix(full.drive) if os.name == "nt" else str(full)


def mount_of(path: Path, mounts: list[Mount]) -> Mount | None:
    """The mount holding `path`: the longest mount point that is the path or one of its parents."""
    full = _mount_path(path)
    best: Mount | None = None
    for m in mounts:
        point = m.point.rstrip("/") or "/"
        inside = full == point or full.startswith(point + "/") or point == "/"
        if inside and (best is None or len(point) >= len(best.point.rstrip("/") or "/")):
            best = m
    return best


def shared_reason(path: Path, mounts: list[Mount] | None = None) -> str:
    """Why `path` is not a safe home for c5t files on Pop; '' when it is fine."""
    mounts = read_mounts() if mounts is None else mounts
    full = _mount_path(path)
    if full == "/mnt/c" or full.startswith("/mnt/c/"):
        return f"{path}: under /mnt/c, the Windows C: disk shared with Pop"
    m = mount_of(Path(full), mounts)
    if m is None:
        return ""
    if m.fstype in SHARED_TYPES:
        return f"{path}: on {m.fstype} ({m.point}), a disk Windows can also write"
    return ""
