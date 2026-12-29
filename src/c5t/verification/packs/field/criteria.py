"""Reads the locked criteria of a field case (tolerances, convergence rules) and their hash.

The criteria file is protected (the owner signs it); the check never changes it. Its sha256 is the
reference a PASS names, so editing a tolerance changes every receipt that used it.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .result import InputError


@dataclass(frozen=True)
class Criteria:
    max_rel_error: float  # finest mesh vs the closed form (max over nodes / max |T|)
    min_order: float  # observed L2 order between the two finest meshes
    min_levels: int  # how many meshes the convergence study needs
    max_balance: float  # |heat out - heat made| / heat made on the finest mesh
    sha256: str


def load(path: Path) -> Criteria:
    try:
        raw = path.read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))["criteria"]
        out = Criteria(
            max_rel_error=float(data["max_rel_error"]),
            min_order=float(data["min_order"]),
            min_levels=int(data["min_levels"]),
            max_balance=float(data["max_balance"]),
            sha256="sha256:" + hashlib.sha256(raw).hexdigest(),
        )
    except (OSError, KeyError, ValueError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise InputError(f"criteria unreadable: {exc}") from exc
    if out.max_rel_error <= 0 or out.max_balance <= 0 or out.min_levels < 3:
        raise InputError("criteria need positive tolerances and at least 3 mesh levels")
    return out
