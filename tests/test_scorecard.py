"""B8 scorecard: rows grouped by the Base B ``axis``, validation state shown, no single score."""

from __future__ import annotations

import hashlib

import pytest

from c5t.verification.loop import annex, scorecard, verifier

SHA = "a" * 64
CRITERIA = b"""[verifiers.sym]
argv = ["python", "sym.py"]
timeout_s = 5

[[criteria]]
id = "cov"
axis = "code"
metric = "coverage"
unit = "1"
comparator = ">="
target = 0.85
method = "sym"

[[criteria]]
id = "energy"
axis = "physics"
validated_against_real_data = false
metric = "residual"
unit = "J"
comparator = "<="
target = 1e-6
method = "sym"

[[criteria]]
id = "bench"
axis = "physics"
validated_against_real_data = true
metric = "residual"
unit = "N*m"
comparator = "<="
target = 0.1
method = "sym"

[[criteria]]
id = "legacy"
metric = "value"
unit = "1"
comparator = "<="
target = 1.0
method = "sym"
"""


def _row(cid: str, verdict: str) -> dict[str, object]:
    return {
        "criterion_id": cid,
        "claim_id": cid,
        "claim": "",
        "layer": "",
        "method": "sym",
        "tool_version": "",
        "argv": ["python", "sym.py"],
        "rc": 0,
        "value": 1.0,
        "unit": "1",
        "status": "",
        "verdict": verdict,
        "reason": "",
        "origin": "",
        "criterion_sha256": SHA,
        "toolchain_sha256": SHA,
        "reproduce": "cd <base_tree> && python sym.py",
    }


def _receipt(criteria: bytes, *rows: dict[str, object]) -> dict[str, object]:
    digest = hashlib.sha256(criteria).hexdigest()
    return verifier.Receipt(digest, verifier.FAIL, rows, SHA).to_event()


def test_rows_grouped_by_axis_with_validation_state() -> None:
    receipt = _receipt(
        CRITERIA,
        _row("cov", verifier.PASS),
        _row("energy", verifier.PASS),
        _row("bench", verifier.FAIL),
        _row("legacy", verifier.INDETERMINATE),
    )
    card = scorecard.build(CRITERIA, receipt)
    assert set(card) == {"code", "physics", "unassigned"}
    assert card["code"]["rows"] == [
        {"criterion_id": "cov", "verdict": "PASS", "validated_against_real_data": None}
    ]
    assert card["physics"]["rows"] == [
        {"criterion_id": "energy", "verdict": "PASS", "validated_against_real_data": False},
        {"criterion_id": "bench", "verdict": "FAIL", "validated_against_real_data": True},
    ]
    assert card["physics"]["counts"] == {"PASS": 1, "FAIL": 1, "INDETERMINATE": 0, "SKIPPED": 0}
    assert card["unassigned"]["counts"]["INDETERMINATE"] == 1
    assert all(set(axis) == {"counts", "rows"} for axis in card.values())  # no score anywhere


def test_unmeasured_criterion_and_unknown_row_are_shown() -> None:
    card = scorecard.build(CRITERIA, _receipt(CRITERIA, _row("ghost", verifier.PASS)))
    assert card["unassigned"]["rows"][0] == {
        "criterion_id": "ghost",
        "verdict": "PASS",
        "validated_against_real_data": None,
    }
    unmeasured = [row["criterion_id"] for row in card["physics"]["rows"]]
    assert unmeasured == ["bench", "energy"]
    assert card["physics"]["counts"]["PASS"] == 0
    assert all(row["verdict"] == "" for row in card["physics"]["rows"])


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ('axis = "control"', "axis must be one of"),
        ('axis = "code"\nvalidated_against_real_data = "yes"', "must be a boolean"),
    ],
)
def test_invalid_axis_fields_are_criteria_invalid(line: str, message: str) -> None:
    criteria = CRITERIA.replace(b'id = "legacy"', b'id = "legacy"\n' + line.encode())
    with pytest.raises(verifier.VerifierError, match=message) as caught:
        scorecard.build(criteria, _receipt(criteria))
    assert caught.value.reason == "criteria_invalid"


@pytest.mark.parametrize("criteria", [b"\xff", b"criteria = [", b"criteria = 1"])
def test_unreadable_criteria_are_criteria_invalid(criteria: bytes) -> None:
    with pytest.raises(verifier.VerifierError) as caught:
        scorecard.read_axes(criteria)
    assert caught.value.reason == "criteria_invalid"


def test_criteria_must_be_the_receipts() -> None:
    receipt = _receipt(CRITERIA + b"\n", _row("cov", verifier.PASS))
    with pytest.raises(verifier.VerifierError) as caught:
        scorecard.build(CRITERIA, receipt)
    assert caught.value.reason == "criteria_mismatch"


def test_tampered_receipt_is_refused() -> None:
    receipt = _receipt(CRITERIA, _row("cov", verifier.FAIL))
    results = receipt["results"]
    assert isinstance(results, list)
    results[0]["verdict"] = verifier.PASS
    with pytest.raises(annex.AnnexError, match="receipt_sha256"):
        scorecard.build(CRITERIA, receipt)
