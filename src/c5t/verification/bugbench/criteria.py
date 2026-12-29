"""Reads the locked bench criteria: protected paths, timeout and the red tests of each bug."""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .result import InputError


@dataclass(frozen=True)
class Criteria:
    timeout_s: int
    protected: tuple[str, ...]  # globs relative to the project folder
    bugs: dict[str, tuple[str, ...]]  # bug id -> red test node ids
    sha256: str


def load(path: Path) -> Criteria:
    try:
        raw = path.read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
        bench, bugs = data["bench"], data["bugs"]
        out = Criteria(
            timeout_s=int(bench.get("timeout_s", 120)),
            protected=tuple(str(g) for g in bench["protected"]),
            bugs={str(k): tuple(str(t) for t in v["red"]) for k, v in bugs.items()},
            sha256="sha256:" + hashlib.sha256(raw).hexdigest(),
        )
    except (OSError, KeyError, ValueError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise InputError(f"criteria unreadable: {exc}") from exc
    if not out.bugs or not all(out.bugs.values()):
        raise InputError("every bug needs at least one red test")
    return out
