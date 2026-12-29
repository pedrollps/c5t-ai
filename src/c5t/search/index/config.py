"""Read index.toml: where the indexes live, the project root, the PC roots and scope rules."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from c5t.search.index.scope import Scope


class ConfigError(ValueError):
    """index.toml is missing a value or has a wrong one."""


@dataclass(frozen=True)
class Config:
    """Settings for one index: map folder, project root (L3) and PC roots (RAM)."""

    index_dir: Path
    project_name: str
    project_root: Path | None
    pc_roots: dict[str, Path]
    scope: Scope
    max_bytes: int = 20 * 1024 * 1024
    folder_depth: int = 1
    cutoff: float = 0.5
    sure: float = 0.8


def load(path: Path) -> Config:
    """Parse index.toml; relative paths are taken from the file's folder."""
    try:
        raw = tomllib.loads(path.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}{example_hint()}") from exc
    base = path.parent
    index = raw.get("index", {})
    if "dir" not in index:
        raise ConfigError("[index] dir is required")
    project = raw.get("project", {})
    depth = int(index.get("folder_depth", 1))
    cutoff = float(index.get("cutoff", 0.5))
    sure = float(index.get("sure", 0.8))
    if depth not in (1, 2) or not 0 < cutoff <= sure <= 1:
        raise ConfigError("folder_depth must be 1 or 2, and 0 < cutoff <= sure <= 1")
    return Config(
        index_dir=_resolve(base, index["dir"]),
        project_name=str(project.get("name", "project")),
        project_root=_resolve(base, project["root"]) if "root" in project else None,
        pc_roots={str(k): _resolve(base, v) for k, v in raw.get("pc", {}).items()},
        scope=Scope(tuple(raw.get("scope", {}).get("deny", []))),
        max_bytes=int(float(index.get("max_mb", 20)) * 1024 * 1024),
        folder_depth=depth,
        cutoff=cutoff,
        sure=sure,
    )


def _resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def example_hint() -> str:
    """Where a first index.toml can start from, when the example ships next to this file."""
    example = Path(__file__).with_name("index.example.toml")
    return f" (start from {example})" if example.is_file() else ""
