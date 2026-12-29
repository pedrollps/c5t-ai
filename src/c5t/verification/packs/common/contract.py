"""The result contract every C5T check speaks.

A check is a function that answers one question and returns exactly one
:class:`OracleResult`. The point of the type is that the answer is *auditable*:
it carries its own status, the evidence that produced that status, and — for
anything that is not a plain pass — the reason it is not.

Invariants:

* the four statuses are the whole vocabulary (``PASS``, ``FAIL``,
  ``INDETERMINATE``, ``SKIPPED``); there is no ``INCONCLUSIVE``;
* ``FAIL``, ``INDETERMINATE`` and ``SKIPPED`` must carry a non-empty ``reason``,
  because a negative verdict without an explanation cannot be reviewed;
* ``to_dict()`` and ``from_dict()`` are inverse operations, and the dict form is
  JSON-safe: sorted keys, no ``NaN``/``Infinity``, and no value JSON cannot
  encode (a ``Path``, a ``set``, an arbitrary object) — checked at construction,
  not deferred to ``to_json()``;
* ``status`` crosses the boundary as a plain string so downstream consumers do
  not need to import this module to understand it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

__all__ = ["OracleResult", "Status"]


class Status(StrEnum):
    """The four things a check is allowed to conclude."""

    PASS = "PASS"  # noqa: S105 - public verdict label
    FAIL = "FAIL"
    INDETERMINATE = "INDETERMINATE"
    SKIPPED = "SKIPPED"


#: Statuses that assert something *negative* about the subject, and therefore
#: owe the reader an explanation.
_STATUSES_REQUIRING_REASON: frozenset[Status] = frozenset(
    {Status.FAIL, Status.INDETERMINATE, Status.SKIPPED}
)

_FIELDS: tuple[str, ...] = (
    "check",
    "status",
    "value",
    "unit",
    "tolerance",
    "evidence",
    "reason",
)


def _coerce_status(value: Status | str) -> Status:
    """Accept a :class:`Status` or its exact string spelling; reject the rest."""
    if isinstance(value, Status):
        return value
    if isinstance(value, str):
        try:
            return Status(value)
        except ValueError as exc:
            allowed = ", ".join(s.value for s in Status)
            raise ValueError(f"invalid status {value!r}; expected one of: {allowed}") from exc
    raise ValueError(f"status must be a Status or str, got {type(value).__name__}")


def _locator(field_name: str, path: str) -> str:
    """Turn a ``$``-rooted path into a field-rooted one: ``$.x[0]`` -> ``value.x[0]``."""
    return field_name if path == "$" else f"{field_name}{path[1:]}"


def _check_json_value(value: Any, field_name: str, path: str) -> None:
    """Walk ``value`` and raise at the first thing JSON cannot round-trip.

    The walk exists so the error can *name where* the offending value sits
    (``evidence.artifact``), which ``json.dumps`` alone cannot do. It accepts
    exactly what JSON accepts: ``None``, ``bool``, ``int``, finite ``float``,
    ``str``, mappings with ``str`` keys, and lists/tuples.
    """
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"non-finite float at {_locator(field_name, path)}: {value!r}")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"non-string key at {_locator(field_name, path)}: {key!r}")
            _check_json_value(item, field_name, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check_json_value(item, field_name, f"{path}[{index}]")
        return
    raise ValueError(
        f"{field_name} is not JSON-safe: unsupported {type(value).__name__} "
        f"at {_locator(field_name, path)}"
    )


def _ensure_json_safe(value: Any, field_name: str) -> None:
    """Refuse a value that would only fail later, at ``to_json`` time.

    Checks the shape by hand (for a precise error message) and then proves it
    with the same serialiser callers will use, so ``Path``, ``set``, ``bytes``
    and arbitrary objects are rejected while the check that built the result is
    still on the stack.
    """
    if value is None:
        return
    _check_json_value(value, field_name, "$")
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} is not JSON-safe: {exc}") from exc


def _require_text(value: Any, field_name: str) -> str | None:
    """Validate an optional string field: ``None``, or a non-empty ``str``."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a str or None, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{field_name} must be a non-empty str when present")
    return value


def _normalize_tolerance(self):
    if self.tolerance is not None:
        if not isinstance(self.tolerance, Mapping):
            raise ValueError("tolerance must be a dict or None")
        normalised: dict[str, float] = {}
        for key, item in self.tolerance.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("tolerance keys must be non-empty strs")
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError(f"tolerance[{key!r}] must be a number")
            normalised[key] = float(item)
        object.__setattr__(self, "tolerance", normalised)


def _validate_result_keys(data):
    if not isinstance(data, Mapping):
        raise ValueError(f"from_dict expects a mapping, got {type(data).__name__}")

    keys = set(data)
    expected = set(_FIELDS)
    missing = sorted(expected - keys)
    if missing:
        raise ValueError(f"missing required key(s): {', '.join(missing)}")
    unknown = sorted(keys - expected)
    if unknown:
        raise ValueError(f"unknown key(s): {', '.join(unknown)}")


@dataclass(frozen=True, slots=True)
class OracleResult:
    """One auditable verdict from one check.

    Attributes:
        check: Dotted check id, e.g. ``"units.dimensions"``.
        status: One of the four :class:`Status` values.
        value: The measured value, if the check produced one.
        unit: Unit of ``value`` as a plain string, if it has one.
        tolerance: Tolerance specification, e.g. ``{"abs": 1e-6}``.
        evidence: Machine-readable facts supporting the verdict.
        reason: Why the verdict is not a plain pass. Required for every status
            other than :attr:`Status.PASS`.
    """

    check: str
    status: Status
    value: object | None = None
    unit: str | None = None
    tolerance: dict[str, float] | None = None
    evidence: dict[str, object] | None = None
    reason: str | None = field(default=None)

    def __post_init__(self) -> None:
        if not isinstance(self.check, str) or not self.check.strip():
            raise ValueError("check must be a non-empty str")
        # Normalise str -> Status so callers may pass "PASS" and still get a Status.
        object.__setattr__(self, "status", _coerce_status(self.status))
        _require_text(self.unit, "unit")
        if self.reason is not None and not isinstance(self.reason, str):
            raise ValueError(f"reason must be a str or None, got {type(self.reason).__name__}")

        # A negative verdict owes the reader an explanation; say so directly
        # rather than letting it fall out of the generic string validation.
        if self.status in _STATUSES_REQUIRING_REASON and not (self.reason or "").strip():
            raise ValueError(f"status {self.status.value} requires a non-empty reason")
        _require_text(self.reason, "reason")

        _normalize_tolerance(self)

        if self.evidence is not None and not isinstance(self.evidence, Mapping):
            raise ValueError("evidence must be a dict or None")

        # Refuse anything that would not survive json.dumps: a result that
        # cannot be serialised is not a result, and the failure belongs here
        # rather than in a consumer's report writer.
        _ensure_json_safe(self.value, "value")
        _ensure_json_safe(self.tolerance, "tolerance")
        _ensure_json_safe(self.evidence, "evidence")

    def to_dict(self) -> dict[str, Any]:
        """Return exactly the contract keys, with ``status`` as a plain string."""
        return {
            "check": self.check,
            "status": self.status.value,
            "value": self.value,
            "unit": self.unit,
            "tolerance": None if self.tolerance is None else dict(self.tolerance),
            "evidence": None if self.evidence is None else dict(self.evidence),
            "reason": self.reason,
        }

    def to_json(self) -> str:
        """Serialise deterministically: sorted keys, no NaN/Infinity."""
        return json.dumps(self.to_dict(), sort_keys=True, allow_nan=False)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> OracleResult:
        """Rebuild a result from :meth:`to_dict` output, validating strictly."""
        _validate_result_keys(data)

        status = _coerce_status(data["status"])

        check = data["check"]
        if not isinstance(check, str):
            raise ValueError(f"check must be a str, got {type(check).__name__}")

        tolerance = data["tolerance"]
        if tolerance is not None and not isinstance(tolerance, Mapping):
            raise ValueError("tolerance must be a mapping or None")

        evidence = data["evidence"]
        if evidence is not None and not isinstance(evidence, Mapping):
            raise ValueError("evidence must be a mapping or None")

        return cls(
            check=check,
            status=status,
            value=data["value"],
            unit=data["unit"],
            tolerance=None if tolerance is None else dict(tolerance),
            evidence=None if evidence is None else dict(evidence),
            reason=data["reason"],
        )
