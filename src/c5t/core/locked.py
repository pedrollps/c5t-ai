"""Tagged sha256 hashes ("sha256:<hex>") that locks and receipts use, and the lock check itself."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def tagged_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def tagged_text(text: str) -> str:
    return tagged_bytes(text.encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    """The file's sha256 in the tagged form the locks use: "sha256:<hex>"."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def strict_json(value: Any) -> str:
    """Sorted keys, no spaces, no NaN or infinity: the text a value's hash is taken over."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def mismatch(path: Path, locked: str) -> str:
    """'' when the file is the locked one, else why not."""
    if not locked:
        return f"{path.name}: no locked sha256 given"
    want = locked if locked.startswith("sha256:") else "sha256:" + locked
    have = sha256_file(path)
    return "" if have == want else f"{path.name} is {have}, the lock says {want}"


@dataclass(frozen=True)
class LockState:
    """One file against its lock: ``ok``, ``missing`` (no lock given) or ``changed``."""

    name: str
    actual: str
    locked: str | None

    @property
    def state(self) -> str:
        if self.locked is None:
            return "missing"
        return "ok" if self.locked == self.actual else "changed"

    def to_dict(self) -> dict[str, Any]:
        return {"actual": self.actual, "locked": self.locked, "state": self.state}


def check_lock(name: str, path: Path, locks: Mapping[str, str]) -> LockState:
    """Hash ``path`` and compare it with ``locks[name]`` if there is one."""
    return LockState(name=name, actual=sha256_file(path), locked=locks.get(name))


def named(states: list[LockState], state: str) -> list[str]:
    return [s.name for s in states if s.state == state]
