"""B8: two-axis scorecard (ADR-0032 §6 and §12, ADR-0041 item 4), no single score.

Only what ADR-0032 settles is built: each ``[[criteria]]`` table of the Base B
``criteria.toml`` may declare ``axis = "code" | "physics"`` and
``validated_against_real_data = true | false``; the scorecard groups the Verifier receipt rows
by axis and shows each row's verdict and validation state. There is no score, no total, and
no per-axis verdict: the receipt ``aggregate`` stays the only verdict.

The criteria bytes must be the ones the receipt was measured against (their SHA-256 equals
the receipt ``criteria_sha``) and the receipt must pass ``annex.check_receipt``; otherwise
nothing is built. An ``axis`` or ``validated_against_real_data`` of the wrong type or value is
``criteria_invalid``, as in the Verifier. Left open by the ADRs, so shown, not decided:
a criterion without ``axis`` goes to ``unassigned``; a missing ``validated_against_real_data``
is ``None``; a criterion with no receipt row keeps verdict ``""`` (not measured).
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Mapping
from typing import Final, cast

from . import annex
from .verifier import VERDICTS, VerifierError

AXES: Final[tuple[str, ...]] = ("code", "physics")
UNASSIGNED: Final[str] = "unassigned"

_Axis = tuple[str, bool | None]  # axis (or UNASSIGNED), validated_against_real_data


def _axis_of(table: Mapping[str, object]) -> _Axis:
    axis = table.get("axis", UNASSIGNED)
    if axis != UNASSIGNED and axis not in AXES:
        raise VerifierError("criteria_invalid", f"axis must be one of {AXES}: {axis!r}")
    validated = table.get("validated_against_real_data")
    if validated is not None and not isinstance(validated, bool):
        raise VerifierError("criteria_invalid", "validated_against_real_data must be a boolean")
    return str(axis), validated


def read_axes(criteria: bytes) -> dict[str, _Axis]:
    """criterion id -> (axis, validated_against_real_data), from raw ``criteria.toml`` bytes."""
    try:
        data = tomllib.loads(criteria.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise VerifierError("criteria_invalid", f"criteria is not UTF-8 TOML: {exc}") from exc
    raw = data.get("criteria", [])
    if not isinstance(raw, list):
        raise VerifierError("criteria_invalid", "criteria must be an array of tables")
    axes: dict[str, _Axis] = {}
    for entry in cast(list[object], raw):
        table = cast(dict[str, object], entry) if isinstance(entry, dict) else {}
        axes[str(table.get("id", ""))] = _axis_of(table)
    return axes


def _empty() -> dict[str, object]:
    return {"counts": dict.fromkeys(VERDICTS, 0), "rows": []}


def _add(card: dict[str, dict[str, object]], cid: str, verdict: str, axis: _Axis) -> None:
    bucket = card[axis[0]]
    if verdict:
        counts = cast(dict[str, int], bucket["counts"])
        counts[verdict] += 1
    rows = cast(list[dict[str, object]], bucket["rows"])
    rows.append({"criterion_id": cid, "verdict": verdict, "validated_against_real_data": axis[1]})


def build(criteria: bytes, receipt: dict[str, object]) -> dict[str, dict[str, object]]:
    """``{"code": ..., "physics": ..., "unassigned": ...}``, each ``{"counts", "rows"}``."""
    annex.check_receipt(receipt)
    if hashlib.sha256(criteria).hexdigest() != receipt["criteria_sha"]:
        raise VerifierError("criteria_mismatch", "criteria bytes are not the receipt's")
    axes = read_axes(criteria)
    card = {name: _empty() for name in (*AXES, UNASSIGNED)}
    seen: set[str] = set()
    for row in cast(list[dict[str, object]], receipt["results"]):
        cid = str(row["criterion_id"])
        seen.add(cid)
        _add(card, cid, str(row["verdict"]), axes.get(cid, (UNASSIGNED, None)))
    for cid in sorted(axes.keys() - seen):
        _add(card, cid, "", axes[cid])
    return card
