"""Reads the tip displacements out of a CalculiX .dat file (Rust reader when installed).

Each "node ux uy uz" row gives its last number. The rules are byte rules, so the optional Rust
reader (ccx-rs, the wheel ``c5t-ccx-read``) gives the very same list: lines end at ``\\n`` or
``\\r``, a row is four tokens split on ASCII whitespace, the first all ASCII digits, and the
fourth must be a number or the read fails (an underscore is refused, as Rust refuses it).
``C5T_CCX_PURE_PYTHON=1`` forces the Python reader; without the wheel it is the only one.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path


def uz_python(data: bytes) -> list[float]:
    """The last number of every node row (split per line: 2x faster than a regex)."""
    rows = map(bytes.split, data.splitlines())
    values = [row[3] for row in rows if len(row) == 4 and row[0].isdigit()]
    odd = next((v for v in values if b"_" in v), None)
    if odd is not None:
        raise ValueError(f"not a number: {odd!r}")
    return list(map(float, values))


def _rust() -> Callable[[str], list[float]] | None:
    if os.environ.get("C5T_CCX_PURE_PYTHON"):
        return None
    try:
        from c5t_ccx_read import uz_column
    except ImportError:
        return None
    return uz_column


_FAST = _rust()


def uz(path: Path) -> list[float]:
    """The last column of the .dat file's node rows; ValueError when one isn't a number."""
    return _FAST(str(path)) if _FAST else uz_python(path.read_bytes())


def reader() -> str:
    """Which reader is in use: "rust" or "python"."""
    return "rust" if _FAST else "python"
