"""Reads a genre profile (fiction or technical): which tools run, what may be found, the limits."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from c5t.verification.packs.writing.result import BadInputError

PROFILES = Path(str(resources.files("c5t.verification.packs.writing"))) / "human" / "profiles"


@dataclass(frozen=True)
class Profile:
    genre: str
    calibrated: bool
    vale_styles: tuple[str, ...]
    advice_levels: tuple[str, ...]
    dslop_patterns: dict[str, bool]
    dslop_metrics: dict[str, float]
    limits: dict[str, float]
    ranges: dict[str, tuple[float, float]]
    fiction: dict[str, int] = field(default_factory=dict)
    calibration: dict = field(default_factory=dict)
    source: str = ""


def load(name_or_path: str) -> Profile:
    path = Path(name_or_path)
    if not path.suffix:
        path = PROFILES / f"{name_or_path}.toml"
    try:
        d = tomllib.loads(path.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BadInputError(f"profile {name_or_path}: {exc}") from exc
    if d.get("genre") not in ("fiction", "technical"):
        raise BadInputError(f"profile {path.name}: genre must be fiction or technical")
    ranges = {k: (float(v[0]), float(v[1])) for k, v in d.get("ranges", {}).items()}
    return Profile(
        d["genre"],
        bool(d.get("calibrated")),
        tuple(d.get("vale_styles", [])),
        tuple(d.get("advice_levels", ["suggestion"])),
        dict(d.get("dslop", {}).get("patterns", {})),
        dict(d.get("dslop", {}).get("metrics", {})),
        {k: float(v) for k, v in d.get("limits", {}).items()},
        ranges,
        dict(d.get("fiction", {})),
        dict(d.get("calibration", {})),
        str(path),
    )
