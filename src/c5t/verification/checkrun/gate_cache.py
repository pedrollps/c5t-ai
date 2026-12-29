"""Remembers gate steps that passed on the very same input bytes and tool, so a repeat skips them.

A step's key is a sha256 over its command (the repo folder written as ``<root>``), the tool that
runs it (Python's version and the tool file's path, size and date; for cargo also ``rustc -vV``)
and every file the step reads, by path and bytes. Only a PASS is kept: a step whose key matches
one that passed before is not run again and its row says ``cached``. The tools are
deterministic on the same bytes, so a cached row proves what a fresh run would. The size step
(lizard) is kept per file, because its limits are per function: after a change only the
changed files are measured again. The licence and advisory step also keys on the advisory
database's commit (``advisories``), so a newer database runs it again; with no database there
it is never cached.

``C5T_GATE_CACHE`` names the cache file; ``0`` turns caching off. Default: the user's cache
folder, ``c5t/gate-cache.json``. A cache that can't be read counts as empty.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from c5t.core.lock import FileLock
from c5t.core.replace import replace

SKIP_DIRS = {"__pycache__", ".ruff_cache", ".pytest_cache", "target", ".git"}
ROOT_FILES = ("pyproject.toml", ".importlinter", "MAP.md", "setup.cfg", "ruff.toml")
KEEP = {"steps": 400, "size": 20000}  # most recent keys kept


def path() -> Path | None:
    raw = os.environ.get("C5T_GATE_CACHE", "")
    if raw == "0":
        return None
    if raw:
        return Path(raw)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    return Path(base) / "c5t" / "gate-cache.json"


def files(top: Path, root: Path) -> list[Path]:
    """Every file under ``top`` a step could read, caches and build folders left out."""
    found = (p for p in top.rglob("*") if p.is_file())
    return sorted(p for p in found if not SKIP_DIRS & set(p.relative_to(root).parts))


def hashes(paths: Iterable[Path]) -> dict[Path, str]:
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def digest(found: dict[Path, str], root: Path) -> str:
    """One hash over the files' paths (relative to the repo) and their bytes' hashes."""
    rows = sorted(f"{p.relative_to(root).as_posix()}\0{h}" for p, h in found.items())
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def _stat(tool: str) -> str:
    found = shutil.which(tool) or tool
    try:
        st = os.stat(found)
    except OSError:
        return f"{tool}:missing"
    return f"{found}:{st.st_size}:{int(st.st_mtime)}"


@cache
def _rustc() -> str:
    try:
        done = subprocess.run(
            ["rustc", "-vV"],  # noqa: S607 (fixed argv, the toolchain on PATH)
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError:
        return "rustc:missing"
    return done.stdout


def tool_id(argv: list[str]) -> str:
    """What runs the step: the Python and module, or the binary (and toolchain for cargo)."""
    if len(argv) > 2 and argv[1] == "-m":
        spec = importlib.util.find_spec(argv[2].split(".")[0])
        origin = spec.origin if spec and spec.origin else argv[2]
        return f"{sys.version}|{_stat(origin)}"
    if Path(argv[0]).name.startswith("cargo"):
        sub = argv[1] if len(argv) > 1 else ""
        return f"{_stat(argv[0])}|{_stat('cargo-' + sub)}|{_rustc()}"
    return _stat(argv[0])


def advisories(dbs: Path) -> str:
    """Which advisory database is on disk: each copy's name and its git refs, '' when none."""
    parts = []
    for db in sorted(d for d in dbs.glob("advisory-db-*") if d.is_dir()):
        git = db / ".git"
        refs = [git / "HEAD", git / "packed-refs", *sorted((git / "refs").rglob("*"))]
        parts += [db.name, *(r.read_text("utf-8", "replace") for r in refs if r.is_file())]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest() if parts else ""


def key(argv: list[str], root: Path, inputs: str) -> str:
    return keyed(command_identity(argv, root), inputs)


def command_identity(argv, root):
    return [a.replace(str(root), "<root>") for a in argv], tool_id(argv)


def keyed(identity, inputs):
    blob = json.dumps([*identity, inputs])
    return hashlib.sha256(blob.encode()).hexdigest()


class Cache:
    """The kept keys of passing steps, and per-file passes for the size step."""

    def __init__(self) -> None:
        self.file = path()
        self.data: dict[str, Any] = {"steps": {}, "size": {}}
        if self.file and self.file.is_file():
            try:
                loaded = json.loads(self.file.read_text("utf-8"))
                self.data = {"steps": loaded.get("steps", {}), "size": loaded.get("size", {})}
            except (OSError, ValueError, AttributeError):
                pass
        self.new: dict[str, dict[str, str]] = {"steps": {}, "size": {}}

    @property
    def on(self) -> bool:
        return self.file is not None

    def passed(self, k: str) -> str:
        return self.data["steps"].get(k, "")

    def size_passed(self, k: str) -> bool:
        return k in self.data["size"]

    def keep(self, part: str, k: str) -> None:
        self.new[part][k] = datetime.now(UTC).isoformat(timespec="seconds")

    def save(self) -> None:
        if not (self.file and (self.new["steps"] or self.new["size"])):
            return
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(self.file):
            fresh = Cache()
            for part in ("steps", "size"):
                merged = {**fresh.data[part], **self.new[part]}
                newest = sorted(merged.items(), key=lambda kv: kv[1])[-KEEP[part] :]
                fresh.data[part] = dict(newest)
            tmp = self.file.with_name(self.file.name + ".tmp")
            tmp.write_text(json.dumps(fresh.data, sort_keys=True), "utf-8")
            replace(tmp, self.file)
