"""The checks this pack offers, by id, for `c5t-circuit-check <check_id>`."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import drc, spice
from .result import CheckResult

CHECKS: dict[str, Callable[[dict[str, Any], Path], CheckResult]] = {
    "circuit.spice_meas": spice.check,
    "circuit.kicad_drc": drc.check,
}
