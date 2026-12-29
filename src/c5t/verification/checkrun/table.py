"""Which command runs each check id: the cloud packs by name, everything else by the PC packs.

Each pack keeps its own command line; c5t-check only picks it and starts it in a new process,
so packs stay apart (the only link is a subprocess, as on the PC). Module names here are the
staging names; the one-repo build rewrites them to their place under c5t.verification.packs.
"""

from __future__ import annotations

# module run with `python -m`, extra words before the check id, and the ids it owns
PACKS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("c5t.verification.packs.circuit", (), ("circuit.kicad_drc", "circuit.spice_meas")),
    ("c5t.verification.packs.control.options", (), ("control.options",)),
    (
        "c5t.verification.packs.data.cli",
        (),
        ("data.hash", "data.limits", "data.residual", "data.schema"),
    ),
    (
        "c5t.verification.packs.ecvt",
        (),
        ("ecvt.equations", "ecvt.reengage", "ecvt.seeds", "ecvt.units"),
    ),
    ("c5t.verification.packs.field", (), ("field.ccx_beam", "field.fem")),
    (
        "c5t.verification.packs.firmware",
        (),
        (
            "firmware.back_to_back",
            "firmware.board",
            "firmware.misra",
            "firmware.readback",
            "firmware.renode",
            "firmware.unit_tests",
        ),
    ),
    ("c5t.verification.checkrun.gate", (), ("gate.repo",)),
    ("c5t.verification.packs.lean", (), ("lean.statements", "lean.theorem")),
    (
        "c5t.verification.packs.model.cli",
        (),
        (
            "model.energy_balance",
            "model.paths_agree",
            "model.reference",
            "model.requirements",
            "model.units",
        ),
    ),
    ("c5t.verification.packs.optimization.cli", (), ("optimization.cma", "optimization.morris")),
    ("c5t.verification.packs.reason", (), ("reason.requirements", "reason.rules")),
    ("c5t.verification.packs.sense", (), ("sense.balance", "sense.limits", "sense.units")),
    (
        "c5t.verification.packs.writing",
        ("check",),
        (
            "style.content_invariant",
            "style.contract",
            "style.parity",
            "style.reproducible",
            "writing.equations",
            "writing.markers",
            "writing.numbers",
            "writing.prose",
        ),
    ),
)

# The PC packs' own c5t-check (control's nine checks, phys, paper, search candidates). It
# exists only in the one repo built on the PC; anywhere else an id not listed above is unknown.
FALLBACK = "c5t.verification.packs.common.cli:main"


def command(check_id: str) -> tuple[str, tuple[str, ...]] | None:
    """(module, words before the id) for a cloud pack check, None for any other id."""
    for module, before, ids in PACKS:
        if check_id in ids:
            return module, before
    return None


def known() -> list[str]:
    return sorted(i for _, _, ids in PACKS for i in ids)
