"""Result shapes shared by every simulation path and every check."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = [
    "SKIP_REASONS",
    "CheckResult",
    "Meta",
    "ModelRunError",
    "SimResult",
    "Status",
    "ToolMissingError",
]

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = None
    nonfinite = "keep"


class ToolMissingError(RuntimeError):
    """A tool this path needs (OpenModelica, OMPython, FMPy) is not available."""


class ModelRunError(RuntimeError):
    """The tool was available but the model did not run to the end."""


@dataclass(frozen=True)
class Meta:
    """What the receipt needs to reproduce a run."""

    path: str
    tool: str
    tool_version: str
    licence: str
    model_name: str
    model_hash: str
    params_hash: str
    params: dict[str, float]
    param_units: dict[str, str]
    solver: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SimResult:
    """Time series from one run plus its metadata."""

    time: np.ndarray
    series: dict[str, np.ndarray]
    units: dict[str, str]
    meta: Meta

    def output(self, name: str) -> np.ndarray:
        if name not in self.series:
            raise KeyError(f"output {name!r} not in result ({sorted(self.series)})")
        return self.series[name]

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": self.time.tolist(),
            "series": {k: v.tolist() for k, v in self.series.items()},
            "units": dict(self.units),
            "meta": self.meta.to_dict(),
        }
