"""The result shape the judge reads from a pack check.

Mirrors common's OracleResult (4 statuses, reason required). When this pack moves into
c5t, replace this class with the one from the common pack and keep the field names.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

STATUSES = ("PASS", "FAIL", "INDETERMINATE", "SKIPPED")
SKIP_REASONS = ("tool_missing", "license_missing")


@dataclass(frozen=True)
class OracleResult:
    value: Any
    unit: str
    status: str
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"unknown status: {self.status!r}")
        if not self.reason:
            raise ValueError("reason is required")
        if self.status == "PASS":
            raise ValueError("search never gives a verdict, so it never returns PASS")
        if self.status == "SKIPPED" and self.reason.split(":", 1)[0] not in SKIP_REASONS:
            raise ValueError(f"SKIPPED needs a reason from {SKIP_REASONS}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
