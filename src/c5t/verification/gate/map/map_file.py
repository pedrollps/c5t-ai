"""Builds MAP.md: every .py and .rs of the repo by folder, each with the line that says its job.

The text depends only on the files, sorted by path, so building it twice gives the same bytes
and `c5t-map check` can tell when someone changed a file without rebuilding the map.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .purpose import NoPurpose, read

SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".ruff_cache",
        ".pytest_cache",
        "build",
        "dist",
        ".c5t",
        ".mypy_cache",
        ".tox",
        "target",
    }
)
HEADER = (
    "# MAP\n\n"
    "Every Python and Rust file in this repo, by folder, with the line that says its job.\n"
    "Built by `c5t-map write`; `c5t-map check` (a gate check) fails when this file is stale\n"
    "or a file has no such line. Don't edit it by hand.\n"
)


FROZEN = "practice data, kept byte for byte: no job line added"


@dataclass(frozen=True)
class Entry:
    rel: PurePosixPath
    job: str | None  # None when the file has no usable line
    problem: str = ""

    @property
    def frozen(self) -> bool:
        """Fixture files are inputs that locks hash, so a missing line there is noted, not fixed."""
        return "fixtures" in self.rel.parts[:-1]


def python_files(root: Path) -> list[PurePosixPath]:
    out = []
    for path in [*root.rglob("*.py"), *root.rglob("*.rs")]:
        rel = path.relative_to(root)
        # The separately locked STL interpreter installs third-party code here.
        if (
            rel.parts[:3] in {(".tools", "rtamt", "Lib"), (".tools", "rtamt", "Scripts")}
            and (root / ".tools/rtamt/pyvenv.cfg").is_file()
        ):
            continue
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel.parts[:-1]):
            continue
        out.append(PurePosixPath(rel.as_posix()))
    return sorted(out)


def entries(root: Path) -> list[Entry]:
    out = []
    for rel in python_files(root):
        try:
            out.append(Entry(rel, read(root / rel)))
        except (NoPurpose, OSError, UnicodeDecodeError) as exc:
            out.append(Entry(rel, None, str(exc)))
    return out


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render(items: Iterable[Entry]) -> str:
    parts = [HEADER]
    folder: PurePosixPath | None = None
    for item in items:
        if item.rel.parent != folder:
            folder = item.rel.parent
            parts.append(f"\n## {folder.as_posix() if str(folder) != '.' else '(root)'}\n\n")
            parts.append("| File | Job |\n|---|---|\n")
        if item.job is not None:
            job = item.job
        else:
            job = f"({FROZEN})" if item.frozen else "**no job line**"
        parts.append(f"| `{item.rel.name}` | {_cell(job) or '(empty package marker)'} |\n")
    return "".join(parts)
