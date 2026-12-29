"""The plan's F3 "done when", on the synthetic zeta meeting."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

from c5t.decisions.meeting.decision import Approver, Decision, decide
from c5t.decisions.meeting.meeting import Meeting, Phase
from c5t.decisions.meeting.requirements import RequirementBook

from .conftest import ROOT, ZETA, load

sys.path.insert(0, str(ROOT / "tools"))
import make_zeta_fixture as gen


def test_generator_rebuilds_the_fixture_byte_for_byte(tmp_path: Path) -> None:
    for path in gen.write(tmp_path):
        assert path.read_bytes() == (ZETA / path.name).read_bytes(), path.name


@pytest.mark.parametrize("option_id", ["O1", "O2", "O3"])
def test_verdicts_match_the_statement_formula(option_id: str) -> None:
    zeta = gen.ZETAS[option_id]
    mp = 100.0 * math.exp(-math.pi * zeta / math.sqrt(1.0 - zeta**2))
    expected = "PASS" if mp <= 5.0 else "FAIL"
    assert load("receipt-index.json")[gen.receipt_id(option_id)] == expected


def test_meeting_gives_options_with_sources_and_owner_locks() -> None:
    index = load("receipt-index.json")
    data = {
        "id": "M1",
        "question": "zeta?",
        "seats": load("seats.json"),
        "requirements": ["R-OS"],
        "envelopes": load("envelopes.json"),
    }
    m = Meeting.from_dict(data, index.get)
    assert m.phase is Phase.CONSENSUS_READY and m.round == 2
    assert [s.option.id for s in m.live_options()] == ["O2", "O3"]
    for state in m.options.values():
        kinds = {ref.kind for ref in state.option.evidence}
        assert kinds == {"receipt", "source"}
    book = RequirementBook()
    book.draft("R-OS", (ZETA / "R-OS.toml").read_text("utf-8"))
    book.draft("R-OS", (ZETA / "R-OS-tampered.toml").read_text("utf-8"))  # DRAFT moves freely
    book.draft("R-OS", (ZETA / "R-OS.toml").read_text("utf-8"))
    d = decide(m, Decision("M1", "O2", Approver.OWNER, "Owner", "margin", 0.0, locks=("R-OS",)))
    book.lock("R-OS", d, "ADR-0045")
    tampered = (ZETA / "R-OS-tampered.toml").read_text("utf-8")
    assert book.check("R-OS", tampered).blocking
    assert "max = 5.0" in book.effective("R-OS").criterion


def test_data_residual_tolerance_goes_through_the_same_cycle() -> None:
    """FX-DATA's residual tolerance is a requirement like any other (plan F3)."""
    book = RequirementBook()
    book.draft("R-RESID", '[R-RESID]\nquantity = "model_vs_measured_rms"\nmax = 0.02\n')
    with pytest.raises(ValueError, match="LOCK needs the owner's decision"):
        book.lock(
            "R-RESID",
            Decision("M2", "O1", Approver.SYSTEM, "gate", "r", 0.0, locks=("R-RESID",)),
            "ADR-0046",
        )
