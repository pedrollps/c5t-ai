"""Every model check the judge can call, by id."""

from __future__ import annotations

from c5t.verification.packs.model.after_fail_check import guarded
from c5t.verification.packs.model.checks import CHECKS as BASE
from c5t.verification.packs.model.checks import Check
from c5t.verification.packs.model.energy import check_energy
from c5t.verification.packs.model.stl import check_requirements
from c5t.verification.packs.model.units_check import check_units

_PLAIN: dict[str, Check] = BASE | {
    "model.units": check_units,
    "model.energy_balance": check_energy,
    "model.requirements": check_requirements,
}
# every check keeps a verdict history when C5T_JUDGE_HISTORY is set (after_fail.py)
CHECKS: dict[str, Check] = {cid: guarded(cid, check) for cid, check in _PLAIN.items()}
