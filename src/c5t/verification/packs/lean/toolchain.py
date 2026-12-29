"""Describes the pinned toolchain: Lean and Mathlib versions and one hash over the pin files."""

from __future__ import annotations

import json
from pathlib import Path

from .hashing import text_sha256

PIN_FILES = ("lean-toolchain", "lakefile.toml", "lake-manifest.json")


def lean_pin(project: Path) -> str:
    path = Path(project) / "lean-toolchain"
    return path.read_text("utf-8").strip() if path.is_file() else "unpinned"


def mathlib_rev(project: Path) -> str:
    """Mathlib's commit from lake-manifest.json (written by ``lake update``), else 'unresolved'."""
    path = Path(project) / "lake-manifest.json"
    try:
        packages = json.loads(path.read_text("utf-8")).get("packages", [])
    except (OSError, ValueError):
        return "unresolved"
    for p in packages:
        if isinstance(p, dict) and p.get("name") == "mathlib":
            return str(p.get("rev", "unresolved"))
    return "unresolved"


def toolchain_hash(project: Path) -> str:
    """Hash over the pin files that exist, each tagged with its name."""
    parts = []
    for name in PIN_FILES:
        path = Path(project) / name
        if path.is_file():
            parts.append(f"{name}\n{path.read_text(encoding='utf-8')}")
    return text_sha256("\n\0\n".join(parts))
