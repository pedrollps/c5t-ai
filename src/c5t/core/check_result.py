"""The one result shape every tool check hands the judge: value, unit, status, evidence, reason.

Each tool's own result.py used to carry a copy of this (nine copies, small differences).
They now subclass CheckResult here and set only what differs: which SKIPPED reasons they
allow and how infinities and NaN are written. When the PC's common pack comes in, it
replaces this one file instead of nine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar, Literal

Nonfinite = Literal["null", "text", "keep"]


class Status(StrEnum):
    """The four statuses a check can return."""

    PASS = "PASS"  # noqa: S105 (a status word, not a password)
    FAIL = "FAIL"
    INDETERMINATE = "INDETERMINATE"
    SKIPPED = "SKIPPED"


SEVERITY = {Status.PASS: 0, Status.SKIPPED: 1, Status.INDETERMINATE: 2, Status.FAIL: 3}


def worst(statuses: list[Status]) -> Status:
    """The most severe status of a list; an empty list is INDETERMINATE."""
    return max(statuses, key=SEVERITY.__getitem__, default=Status.INDETERMINATE)


def _nonfinite(value: float, nonfinite: Nonfinite) -> Any:
    if nonfinite == "null":
        return None
    return "nan" if math.isnan(value) else ("inf" if value > 0 else "-inf")


def json_safe(value: Any, nonfinite: Nonfinite = "null", str_keys: bool = False) -> Any:
    """Make a value strict JSON: NaN and infinities become null ("null") or text ("text")."""
    if nonfinite == "keep":
        return value
    if isinstance(value, float) and not math.isfinite(value):
        return _nonfinite(value, nonfinite)
    if isinstance(value, dict):
        return {
            (str(k) if str_keys else k): json_safe(v, nonfinite, str_keys) for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [json_safe(v, nonfinite, str_keys) for v in value]
    return value


@dataclass(frozen=True)
class CheckResult:
    """What a check returns. A PASS must name its locked reference in evidence["reference"];
    without one the class refuses to be built, so a tool never gives PASS on its own.
    """

    value: float | None
    unit: str
    status: Status
    evidence: dict[str, Any]
    reason: str

    # None: any SKIPPED reason (model, optimization and writing word theirs freely for now)
    skip_reasons: ClassVar[tuple[str, ...] | None] = ("tool_missing",)
    nonfinite: ClassVar[Nonfinite] = "null"
    str_keys: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.reason:
            raise ValueError("reason is required")
        if self.status is Status.PASS and not self.evidence.get("reference"):
            raise ValueError("PASS needs a locked reference in evidence['reference']")
        if (
            self.status is Status.SKIPPED
            and self.skip_reasons is not None
            and self.reason.split(":", 1)[0] not in self.skip_reasons
        ):
            raise ValueError(f"SKIPPED needs a reason from {self.skip_reasons}")

    def to_dict(self) -> dict[str, Any]:
        """The JSON object the judge reads."""
        return {
            "value": json_safe(self.value, self.nonfinite, self.str_keys),
            "unit": self.unit,
            "status": self.status.value,
            "evidence": json_safe(self.evidence, self.nonfinite, self.str_keys),
            "reason": self.reason,
        }
