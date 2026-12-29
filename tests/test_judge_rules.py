"""The judge rules of the plan, one test each (c5t Step 1, item 5).

Zero criteria => FAIL is ``test_verifier.test_zero_criteria_fails_vacuously``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_verifier import _base, _criteria, _criterion, _measure, _one, _repo
from test_verifier_receipt import _optional_criterion

from c5t.verification.loop import receipt_schema, verifier


@pytest.mark.parametrize("value", ['"false"', '"true"', "1", "[true]"])
def test_only_optional_true_can_skip(tmp_path: Path, value: str) -> None:
    text = _criteria(_criterion()) + _optional_criterion("lean", "definitely-not-a-tool-xyz")
    repo = _repo(tmp_path, text.replace("optional = true", f"optional = {value}"))
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    assert receipt.entries[1]["verdict"] == verifier.INDETERMINATE
    assert receipt.aggregate == verifier.FAIL


@pytest.mark.parametrize("status", ['"PASS"', "null"])
def test_a_pack_never_promotes_a_value_outside_the_target(tmp_path: Path, status: str) -> None:
    payload = f'{{"value": 11.0, "unit": "1", "status": {status}}}'
    measurement = _measure(_one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload)
    assert verifier.evaluate(_one(), measurement) == verifier.FAIL


@pytest.mark.parametrize("payload", ["{}", '{"status": "PASS"}', '{"status": "RAN"}'])
def test_it_ran_is_indeterminate_never_pass(tmp_path: Path, payload: str) -> None:
    measurement = _measure(_one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload)
    assert measurement.rc == 0
    assert verifier.evaluate(_one(), measurement) == verifier.INDETERMINATE


_SETUP = 'setup = { mass = 1.0, steps = 100, solver = "rk4" }\n'


@pytest.mark.parametrize(
    ("ran_with", "verdict"),
    [
        ('{"mass": 1.0, "steps": 100, "solver": "rk4"}', verifier.PASS),
        ('{"mass": 1, "steps": 100, "solver": "rk4"}', verifier.PASS),
        ('{"mass": 2.0, "steps": 100, "solver": "rk4"}', verifier.INDETERMINATE),
        ('{"mass": true, "steps": 100, "solver": "rk4"}', verifier.INDETERMINATE),
        ('{"mass": 1.0, "steps": 100}', verifier.INDETERMINATE),
        ('{"mass": 1.0, "steps": 100, "solver": "rk4", "dt": 1}', verifier.INDETERMINATE),
        ("null", verifier.INDETERMINATE),
    ],
)
def test_input_gate_the_setup_that_ran_is_the_declared_one(
    tmp_path: Path, ran_with: str, verdict: str
) -> None:
    repo = _repo(tmp_path, _criteria(_criterion().rstrip() + "\n" + _SETUP))
    criterion = verifier.load_criteria(repo, _base(repo)).criteria[0]
    payload = f'{{"value": 1.0, "unit": "1", "setup": {ran_with}}}'
    measurement = _measure(criterion, repo, "--json", payload)
    assert verifier.evaluate(criterion, measurement) == verdict
    if verdict != verifier.PASS:
        assert measurement.reason == "setup_mismatch"


@pytest.mark.parametrize("setup", ["5", "{}", "{ a = [1] }", "{ a = nan }"])
def test_a_bad_setup_declaration_is_refused(tmp_path: Path, setup: str) -> None:
    text = _criteria(_criterion().rstrip() + f"\nsetup = {setup}\n")
    repo = _repo(tmp_path, text)
    with pytest.raises(verifier.VerifierError, match="setup"):
        verifier.load_criteria(repo, _base(repo))


@pytest.mark.parametrize(
    ("payload", "verdict"),
    [
        ('{"value": 1.0, "unit": "1"}', verifier.PASS),
        ('{"value": 1.0, "unit": "m"}', verifier.INDETERMINATE),
        ('{"value": 11.0, "unit": "1"}', verifier.FAIL),
    ],
)
def test_output_gate_the_result_answers_the_criterion(
    tmp_path: Path, payload: str, verdict: str
) -> None:
    measurement = _measure(_one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload)
    assert verifier.evaluate(_one(), measurement) == verdict


def test_origin_of_the_target_reaches_the_receipt(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion().rstrip() + '\norigin = "CITED"\n'))
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    assert receipt.entries[0]["origin"] == "CITED"
    assert receipt_schema.validate_receipt(receipt.to_event()) == []


def test_an_unknown_origin_is_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion().rstrip() + '\norigin = "guess"\n'))
    with pytest.raises(verifier.VerifierError, match="origin"):
        verifier.load_criteria(repo, _base(repo))
