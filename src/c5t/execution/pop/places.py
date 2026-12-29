"""Where c5t keeps its fixed files on Pop: hook programs, locked hashes, config and run state."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .mounts import shared_reason


@dataclass(frozen=True)
class Places:
    bin: Path  # hook and shim, installed by the owner's command (Windows: %LOCALAPPDATA%\c5t\bin)
    locks: Path  # reference hashes, outside every worktree
    config: Path
    state: Path

    def as_dict(self) -> dict[str, str]:
        return {k: str(v) for k, v in self.__dict__.items()}


def _xdg(env: Mapping[str, str], name: str, fallback: Path) -> Path:
    raw = env.get(name, "")
    # The XDG spec says relative values are invalid and must be ignored.
    return Path(raw) if raw and os.path.isabs(raw) else fallback


def places(env: Mapping[str, str] | None = None, home: Path | None = None) -> Places:
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home()) if home is None else home
    data = _xdg(env, "XDG_DATA_HOME", home / ".local" / "share") / "c5t"
    return Places(
        bin=data / "bin",
        locks=data / "locks",
        config=_xdg(env, "XDG_CONFIG_HOME", home / ".config") / "c5t",
        state=_xdg(env, "XDG_STATE_HOME", home / ".local" / "state") / "c5t",
    )


def problems(p: Places, worktree: Path | None = None, mounts=None) -> list[str]:
    """Every fixed folder (and the worktree, if given) must be on a Linux disk, never /mnt/c."""
    found = [shared_reason(path, mounts) for path in (p.bin, p.locks, p.config, p.state)]
    if worktree is not None:
        found.append(shared_reason(worktree, mounts))
        inside = [f for f in (p.bin, p.locks) if _within(f, worktree)]
        found += [f"{f}: inside the worktree {worktree}" for f in inside]
    return [f for f in found if f]


def _within(path: Path, folder: Path) -> bool:
    return path.resolve().is_relative_to(folder.resolve())
