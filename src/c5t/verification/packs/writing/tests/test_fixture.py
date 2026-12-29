"""Runs every check on every FX-WRITE input and compares with esperado.json."""

from __future__ import annotations

import json

import pytest

from c5t.verification.packs.writing.tests.conftest import FIXTURE, HAS_PDFLATEX, HAS_VALE, check

EXPECTED = json.loads((FIXTURE / "esperado.json").read_text("utf-8"))["expected"]
PAIRS = [
    (name, check_id, status) for name, row in EXPECTED.items() for check_id, status in row.items()
]
NEEDS = {"style.reproducible": HAS_PDFLATEX, "writing.prose": HAS_VALE}

# Two mutants use a style file that nothing locks, so since "PASS needs a locked reference"
# these checks give INDETERMINATE, not the PASS that esperado.json lists. Both files are
# protected: the proposed fix (add the style's hash to each mutant's locks) waits on
# the owner's signature. Once a mutant carries its style's lock, its rows expect PASS again.
WAITING_ON_SIGNATURE = {
    (mutant, check_id)
    for mutant in ("mutants/style-drift.json", "mutants/unstable-hash.json")
    for check_id in (
        "writing.numbers",
        "writing.markers",
        "writing.prose",
        "style.contract",
        "style.content_invariant",
        "style.reproducible",
    )
}


def _style_locked(name: str) -> bool:
    data = json.loads((FIXTURE / name).read_text("utf-8"))
    return data.get("style", "") in data.get("locks", {})


@pytest.mark.parametrize(("name", "check_id", "status"), PAIRS)
def test_expected_status(name: str, check_id: str, status: str) -> None:
    fails_before_tool = name.endswith("failed-receipt.json") and check_id != "writing.prose"
    if not NEEDS.get(check_id, True) and not fails_before_tool:
        pytest.skip(f"{check_id} needs an outside tool that is not installed")
    outcome = check(check_id, FIXTURE / name)
    if (name, check_id) in WAITING_ON_SIGNATURE and status == "PASS" and not _style_locked(name):
        status = "INDETERMINATE"
    assert outcome.status == status, outcome.reason
    assert outcome.evidence


def test_every_input_listed() -> None:
    found = {
        p.relative_to(FIXTURE).as_posix()
        for p in FIXTURE.rglob("*.json")
        if p.parent.name in ("fx_write", "mutants") and p.name != "esperado.json"
    }
    assert found == set(EXPECTED)
