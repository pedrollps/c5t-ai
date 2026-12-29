"""Read and validate the JSON input of firmware.back_to_back."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from c5t.verification.packs.firmware.build import source_dir
from c5t.verification.packs.firmware.q15 import Design, check_q15
from c5t.verification.packs.firmware.signals import SIGNALS

KEYS = {
    "design", "reference", "signals", "y0", "source_dir", "base_dir",
    "cc", "sanitize", "timeout_s", "optional",
}  # fmt: skip
SANITIZE = ("auto", "on", "off")
MAX_TAU_OVER_DT = 20_000  # step and saturation signals hold 10 tau: <= 400k samples


@dataclass(frozen=True)
class Request:
    design: Design
    reference: dict[str, Any] | None
    signals: list[str]
    y0: int
    src: Path
    cc: str | None
    sanitize: str
    timeout_s: float
    optional: bool


def _design(raw: Any) -> Design:
    if not isinstance(raw, Mapping):
        raise ValueError("design must be an object with tau and dt (seconds)")
    unknown = set(raw) - {"tau", "dt"}
    if unknown:
        raise ValueError(f"unknown design keys: {sorted(unknown)}")
    design = Design(tau=float(raw["tau"]), dt=float(raw["dt"]))
    _ = design.k_q15  # raises when the coefficient rounds to 0 in Q15
    if design.tau / design.dt > MAX_TAU_OVER_DT:
        raise ValueError(f"tau/dt above {MAX_TAU_OVER_DT}: signals would be too long")
    return design


def _reference(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping) or not raw.get("name"):
        raise ValueError("reference must be an object with at least a name")
    return dict(raw)


def _sanitize(raw: Any) -> str:
    if isinstance(raw, bool):
        return "on" if raw else "off"
    if raw not in SANITIZE:
        raise ValueError(f"sanitize must be one of {SANITIZE} or a boolean")
    return str(raw)


def parse(data: Mapping[str, Any], base: Path | None = None) -> Request:
    unknown = set(data) - KEYS
    if unknown:
        raise ValueError(f"unknown keys: {sorted(unknown)}")
    base = (base or Path.cwd()) / str(data.get("base_dir", "."))
    names = list(data.get("signals") or SIGNALS)
    if not all(isinstance(n, str) for n in names):
        raise ValueError("signals must be a list of names")
    timeout = float(data.get("timeout_s", 30))
    if not 0 < timeout <= 600:
        raise ValueError("timeout_s must be in (0, 600]")
    return Request(
        design=_design(data["design"]),
        reference=_reference(data.get("reference")),
        signals=names,
        y0=check_q15([data.get("y0", 0)], "y0")[0],
        src=source_dir(data.get("source_dir"), base),
        cc=str(data["cc"]) if data.get("cc") else None,
        sanitize=_sanitize(data.get("sanitize", "auto")),
        timeout_s=timeout,
        optional=bool(data.get("optional", False)),
    )
