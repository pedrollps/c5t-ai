"""Claims in a plan stage, each with one of three marks, so nothing passes as more than it is.

The owner's rule (2026-12-25): "it doesn't need to get 100% of the time, but it needs to at least
make sense".

- ``sourced``: from a paper, a book or measured data, with the page or dataset named (a
  citation, or a search answer kept as a turn). Proven outside data.
  An open-web search answer (``c5t-search web``) never makes a claim sourced.
- ``checked``: derived or simulated, and a verification check kept as a turn PASSED against a
  locked reference (the check's evidence names it; every PASS must).
- ``extrapolated``: the model's own reasoning past what is covered. Allowed, but it says what it
  rests on (sourced or checked claims) and it is BLOCKED as nonsense unless it passes the sense
  checks: units, energy or mass balance and physical limits (each a check turn that PASSED),
  and the same order of magnitude as the claim it rests on (worked out here from the numbers).

``confirm`` moves an extrapolated claim to checked when a check on real or lab data PASSES.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical

from .errors import DecisionsError

MARKS = ("sourced", "checked", "extrapolated")
SENSE = ("units", "balance", "limits")
USABLE, BLOCKED = "usable", "blocked"
MAX_DECADES = 1.0  # same order of magnitude: within a factor of ten


def _web(turn: dict[str, Any]) -> bool:
    argv = turn.get("argv") or []
    return len(argv) > 1 and argv[1] == "web"


def _check_turn(turn: dict[str, Any], stage_dir: Path) -> dict[str, Any]:
    """A verification turn that PASSED against a reference: its number, status and reference."""
    if turn.get("kind") != "ask" or turn.get("machine") != "verification":
        raise DecisionsError(f"turn {turn.get('n')} is not a verification check")
    reference = None
    call = stage_dir / turn.get("call", "-")
    if call.is_file():
        printed = json.loads(call.read_text("utf-8")).get("json") or {}
        reference = (printed.get("evidence") or {}).get("reference")
    return {"turn": turn["n"], "status": turn.get("status", ""), "reference": reference}


def _magnitude(value: float | None, unit: str, base: dict[str, Any]) -> str:
    """'' when within a factor of ten of the claim it rests on, else why not."""
    if value is None or base.get("value") is None:
        return "no number to compare with the claim it rests on"
    if unit != base.get("unit"):
        return f"unit {unit!r} differs from {base.get('unit')!r} of {base['id']}"
    if value == 0 or base["value"] == 0 or (value > 0) != (base["value"] > 0):
        return f"{value} and {base['value']} ({base['id']}) can't be compared by size"
    decades = abs(math.log10(value / base["value"]))
    return "" if decades <= MAX_DECADES else f"{decades:.1f} orders of magnitude from {base['id']}"


def _rests(ids: list[str], rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rests = [rows[r] for r in ids if r in rows]
    if not rests or len(rests) != len(ids):
        raise DecisionsError("an extrapolation says which claims of this stage it rests on")
    if any(r["mark"] == "extrapolated" or r["state"] != USABLE for r in rests):
        raise DecisionsError("an extrapolation rests on sourced or checked claims only")
    return rests


class Claims:
    """The stage's claims.json: id -> text, mark, value, evidence, state."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def rows(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text("utf-8"))

    def add(self, claim: dict[str, Any], turns: dict[int, dict[str, Any]]) -> dict[str, Any]:
        """``claim``: id, by, mark, text, value, unit, cite, turn, rests_on, sense, at."""
        rows = self.rows()
        if not claim["id"] or claim["id"] in rows:
            raise DecisionsError(f"claim id {claim['id']!r} is empty or taken")
        if claim["mark"] not in MARKS or not claim["text"].strip() or not claim["by"].strip():
            raise DecisionsError(f"a claim needs who, what and one of the marks {MARKS}")
        row = {k: claim.get(k) for k in ("id", "by", "mark", "text", "value", "unit", "at")}
        by_mark = {
            "sourced": self._sourced,
            "checked": self._checked,
            "extrapolated": self._extrapolated,
        }
        row |= by_mark[claim["mark"]](claim, turns, rows)
        rows[row["id"]] = row
        return self._save(rows, row)

    def confirm(self, claim_id: str, by: str, turn: dict[str, Any], at: str) -> dict[str, Any]:
        """Real or lab data PASSED a check: an extrapolated claim becomes checked."""
        rows = self.rows()
        row = rows.get(claim_id)
        if row is None or row["mark"] != "extrapolated":
            raise DecisionsError(f"{claim_id} is not an extrapolated claim of this stage")
        found = _check_turn(turn, self.path.parent)
        if found["status"] != "PASS" or not found["reference"]:
            raise DecisionsError("confirming takes a check that PASSED against a reference")
        row["history"] = [*row.get("history", []), {"mark": "extrapolated", "state": row["state"]}]
        row |= {"mark": "checked", "state": USABLE, "check": found, "confirmed_by": by}
        row["confirmed_at"] = at
        return self._save(rows, row)

    def _sourced(self, claim: dict[str, Any], turns: dict, _rows: dict) -> dict[str, Any]:
        turn = turns.get(claim.get("turn") or 0)
        if turn is not None and turn.get("machine") == "search" and _web(turn):
            raise DecisionsError(
                "a web page ranks below papers and books: it can back only an "
                "extrapolated claim until a stronger source confirms it"
            )
        if turn is not None and turn.get("machine") == "search":
            return {"state": USABLE, "source": {"turn": turn["n"], "cite": claim.get("cite", "")}}
        if not (claim.get("cite") or "").strip():
            raise DecisionsError("a sourced claim names its page or dataset (or a search turn)")
        return {"state": USABLE, "source": {"cite": claim["cite"]}}

    def _checked(self, claim: dict[str, Any], turns: dict, _rows: dict) -> dict[str, Any]:
        turn = turns.get(claim.get("turn") or 0)
        if turn is None:
            raise DecisionsError("a checked claim points at the check turn that passed")
        found = _check_turn(turn, self.path.parent)
        if found["status"] != "PASS" or not found["reference"]:
            raise DecisionsError("a checked claim needs a check that PASSED against a reference")
        return {"state": USABLE, "check": found}

    def _extrapolated(self, claim: dict[str, Any], turns: dict, rows: dict) -> dict[str, Any]:
        rests = _rests(claim.get("rests_on", []), rows)
        sense, why = self._sense(claim.get("sense") or {}, turns)
        far = _magnitude(claim.get("value"), claim.get("unit") or "", rests[0])
        why += [far] if far else []
        state = BLOCKED if why else USABLE
        return {"rests_on": [r["id"] for r in rests], "sense": sense, "state": state, "why": why}

    def _sense(self, wanted: dict[str, int], turns: dict) -> tuple[dict, list[str]]:
        sense, why = {}, []
        for name in SENSE:
            turn = turns.get(wanted.get(name, 0))
            if turn is None:
                why.append(f"no {name} check")
                continue
            sense[name] = _check_turn(turn, self.path.parent)
            if sense[name]["status"] != "PASS":
                why.append(f"{name} check says {sense[name]['status'] or 'nothing'}")
        return sense, why

    def _save(self, rows: dict[str, dict[str, Any]], row: dict[str, Any]) -> dict[str, Any]:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(canonical(rows) + b"\n")
        tmp.replace(self.path)
        return row
