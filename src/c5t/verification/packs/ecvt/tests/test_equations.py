"""Equation lines: reproduced and sourced lines become CITED receipts that Anexo A reads."""

import json
import shutil
import sys
from pathlib import Path

import pint
import pytest

from c5t.verification.packs.ecvt.checks import CHECKS
from c5t.verification.packs.ecvt.formula import FormulaError, evaluate
from c5t.verification.packs.ecvt.result import Status

HERE = Path(__file__).resolve().parents[1]
WRITING = HERE.parent / "writing" / "src"


@pytest.fixture
def fx(tmp_path):
    dest = tmp_path / "fx_ecvt"
    shutil.copytree(HERE / "fixtures" / "fx_ecvt", dest)
    return dest


def _run(fx):
    data = json.loads((fx / "inputs" / "equations.json").read_text("utf-8"))
    return CHECKS["ecvt.equations"](data, fx / "inputs")


def _edit(fx, old, new):
    path = fx / "equations.toml"
    path.write_text(path.read_text("utf-8").replace(old, new))


def test_cited_and_hypothesis(fx):
    result = _run(fx)
    assert result.status is Status.PASS and result.value == 1
    origins = {x["id"]: x["origin"] for x in result.evidence["lines"]}
    assert origins == {"EQ-RATIO": "CITED", "EQ-SPEED": "HYPOTHESIS"}
    receipts = [
        json.loads(x) for x in (fx / "out" / "receipts.jsonl").read_text("utf-8").splitlines()
    ]
    assert [r["claim_id"] for r in receipts] == ["EQ-RATIO", "EQ-SPEED"]
    assert receipts[0]["value"] == "64" and receipts[0]["origin"] == "CITED"


def test_a_locked_source_turns_hypothesis_into_cited(fx):
    _edit(fx, 'source = ""', 'source = "PRACTICE-BOOK"')
    assert _run(fx).value == 2


def test_wrong_number_fails_and_bad_units_cannot_say(fx):
    _edit(fx, "expected = { value = 64.0", "expected = { value = 65.0")
    result = _run(fx)
    assert result.status is Status.FAIL and "EQ-RATIO: computed 64" in result.reason
    _edit(
        fx, 'expected = { value = 65.0, unit = "N*m" }', 'expected = { value = 64.0, unit = "kg" }'
    )
    result = _run(fx)
    assert result.status is Status.INDETERMINATE and "units don't fit" in result.reason
    _edit(fx, 'expr = "omega * r"', "expr = \"__import__('os')\"")
    assert "not allowed" in _run(fx).reason


def test_formula_pieces():
    ureg = pint.UnitRegistry()
    q = ureg.Quantity
    assert evaluate("sqrt(a) * 2", {"a": q(16.0, "m**2")}, ureg).to("m").magnitude == 8.0
    assert evaluate("-abs(b) + pi * 0", {"b": q(-3.0, "s")}, ureg).magnitude == -3.0
    assert evaluate("exp(x)", {"x": q(0.0, "")}, ureg).magnitude == 1.0
    assert evaluate("+2 ** 3", {}, ureg) == 8
    for bad in ("unknown + 1", "exp(1, 2)", "1 +", "[1]"):
        with pytest.raises(FormulaError):
            evaluate(bad, {}, ureg)


def test_receipts_feed_anexo_a(fx):
    if WRITING.is_dir():  # staging: the writing pack is a sibling piece, not installed
        sys.path.insert(0, str(WRITING))
    build_rows = pytest.importorskip("c5t.verification.packs.writing.annex").build_rows
    receipts_module = pytest.importorskip("c5t.verification.packs.writing.receipts")
    Claim, parse_receipt = receipts_module.Claim, receipts_module.parse_receipt

    _run(fx)
    lines = (fx / "out" / "receipts.jsonl").read_text("utf-8").splitlines()
    receipts = [parse_receipt(json.loads(x)) for x in lines]
    claims = [Claim(r.claim_id, r.claim, r.layer) for r in receipts]
    claims.append(Claim("EQ-NONE", "Practice: a claim with no receipt.", "1"))
    rows = {row.claim_id: row for row in build_rows(claims, receipts)}
    assert rows["EQ-RATIO"].origin == "CITED" and rows["EQ-SPEED"].origin == "HYPOTHESIS"
    assert rows["EQ-NONE"].result == "HYPOTHESIS"


def test_huge_powers_are_refused():
    ureg = pint.UnitRegistry()
    with pytest.raises(FormulaError, match="larger than"):
        evaluate("10 ** 10 ** 10", {}, ureg)
