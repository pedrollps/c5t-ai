"""Reads a locked case file (the problem and its closed form) and returns the case object.

The case is the spec the model is judged against: geometry, material and boundary values that
the owner locked. Its sha256 is part of the reference a PASS names.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from .coax import Coax
from .result import InputError
from .slab import Slab
from .wire import Wire

Case = Slab | Coax | Wire
KINDS: dict[str, Any] = {"slab": Slab, "coax": Coax, "wire": Wire}


def load(path: Path) -> Case:
    try:
        data = tomllib.loads(path.read_text("utf-8"))["case"]
    except (OSError, KeyError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise InputError(f"case unreadable: {exc}") from exc
    kind = data.get("kind")
    if kind not in KINDS:
        raise InputError(f"case kind must be one of {sorted(KINDS)}, got {kind!r}")
    return KINDS[kind].from_dict(data)
