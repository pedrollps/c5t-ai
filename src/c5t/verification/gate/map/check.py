"""The gate check for the file map: every .py says its job, and MAP.md matches the files.

Like `cog --check`: MAP.md is built again in memory and compared byte for byte. The check only
reads; it never writes the map or adds a missing line. Files under a fixtures/ folder are
practice data that locks hash, so they are listed but a missing line there does not fail.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .map_file import entries, render

MAP_NAME = "MAP.md"


@dataclass(frozen=True)
class Result:
    missing: list[tuple[str, str]]  # (file, why)
    stale: bool
    files: int

    @property
    def ok(self) -> bool:
        return not self.missing and not self.stale


def run(root: Path) -> Result:
    found = entries(root)
    wanted = render(found)
    path = root / MAP_NAME
    current = path.read_text("utf-8") if path.is_file() else None
    missing = [(e.rel.as_posix(), e.problem) for e in found if e.job is None and not e.frozen]
    return Result(missing, current != wanted, len(found))


def write(root: Path) -> Path:
    path = root / MAP_NAME
    path.write_text(render(entries(root)), encoding="utf-8", newline="\n")
    return path
