"""B4: Annex A receipt fields, pack status only downgrades, receipt determinism.

Same boundary as ``test_verifier``: the fake verifier runs through a real subprocess.
Helpers are shared with that module (split only to keep both files under 800 lines).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from test_verifier import _base, _criteria, _criterion, _measure, _one, _repo

from c5t.verification.loop import receipt_schema, verifier

# --- B4: Annex A receipt fields, pack status only downgrades, determinism ----


def _optional_criterion(cid: str, argv_tool: str) -> str:
    return (
        f'[verifiers.{cid}]\nargv = ["{argv_tool}"]\ntimeout_s = 5\n\n'
        f'[[criteria]]\nid = "{cid}"\nmetric = "value"\nunit = "1"\ncomparator = "<="\n'
        f'target = 10.0\nmethod = "{cid}"\noptional = true\n\n'
    )


def test_optional_criterion_without_its_tool_is_skipped_end_to_end(tmp_path: Path) -> None:
    text = _criteria(_criterion()) + _optional_criterion("lean", "definitely-not-a-tool-xyz")
    repo = _repo(tmp_path, text)
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    verdicts = {str(e["criterion_id"]): e["verdict"] for e in receipt.entries}
    assert verdicts == {"dummy.value": verifier.PASS, "lean": verifier.SKIPPED}
    assert receipt.aggregate == verifier.PASS


def test_non_optional_criterion_without_its_tool_fails_end_to_end(tmp_path: Path) -> None:
    text = _criteria(_criterion()) + _optional_criterion("lean", "definitely-not-a-tool-xyz")
    repo = _repo(tmp_path, text.replace("optional = true\n", ""))
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    assert receipt.entries[1]["verdict"] == verifier.INDETERMINATE
    assert receipt.entries[1]["reason"] == "missing_tool"
    assert receipt.aggregate == verifier.FAIL


def test_only_optional_criteria_fail_even_when_all_skip(tmp_path: Path) -> None:
    text = "".join(_optional_criterion(c, "definitely-not-a-tool-xyz") for c in ("a", "b"))
    repo = _repo(tmp_path, text)
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    assert {e["verdict"] for e in receipt.entries} == {verifier.SKIPPED}
    assert receipt.aggregate == verifier.FAIL


@pytest.mark.parametrize("rc", ["0", "1"])
def test_pack_fail_with_in_range_value_stays_fail(tmp_path: Path, rc: str) -> None:
    payload = '{"value": 1.0, "unit": "1", "status": "FAIL", "tool_version": "pack 0.1"}'
    measurement = _measure(
        _one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload, "--rc", rc
    )
    assert measurement.status == verifier.FAIL and measurement.tool_version == "pack 0.1"
    assert verifier.evaluate(_one(), measurement) == verifier.FAIL


@pytest.mark.parametrize("rc", ["0", "1"])
def test_pack_fail_keeps_its_reason_and_value(tmp_path: Path, rc: str) -> None:
    payload = '{"value": 3.5, "unit": "1", "status": "FAIL", "reason": "|r| 2 exceeds tolerance"}'
    measurement = _measure(
        _one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload, "--rc", rc
    )
    assert measurement.reason == "pack_fail:|r| 2 exceeds tolerance"
    assert (measurement.value, measurement.unit) == (3.5, "1")
    assert verifier.evaluate(_one(), measurement) == verifier.FAIL


@pytest.mark.parametrize("skip_word", sorted(verifier.SKIP_REASONS))
def test_pack_fail_reason_never_turns_into_a_skip(tmp_path: Path, skip_word: str) -> None:
    payload = json.dumps({"value": 1.0, "unit": "1", "status": "FAIL", "reason": skip_word})
    measurement = _measure(
        _one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload, "--rc", "1"
    )
    assert measurement.reason == f"pack_fail:{skip_word}"
    optional = verifier.Criterion("c", "value", "1", "<=", 10.0, 0.0, "dummy", optional=True)
    assert verifier.evaluate(optional, measurement) == verifier.FAIL


def test_pack_fail_reason_is_ascii_and_bounded(tmp_path: Path) -> None:
    payload = json.dumps(
        {"value": 1.0, "unit": "1", "status": "FAIL", "reason": "\u03a9 " + "x" * 500}
    )
    measurement = _measure(
        _one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload, "--rc", "1"
    )
    assert measurement.reason.isascii() and len(measurement.reason) == 200
    assert measurement.reason.startswith("pack_fail:\\u03a9 xxx")


@pytest.mark.parametrize(
    "payload,reason",
    [
        ('{"value": 1.0, "unit": "1", "status": "INDETERMINATE"}', "pack_indeterminate"),
        ('{"value": 1.0, "unit": "1", "status": "SKIPPED"}', "pack_skipped"),
        ('{"value": 1.0, "unit": "1", "status": "MAYBE"}', "status_invalid"),
        ('{"value": 1.0, "unit": "1", "status": 1}', "status_invalid"),
    ],
)
def test_pack_indeterminate_or_unknown_status_never_passes(
    tmp_path: Path, payload: str, reason: str
) -> None:
    measurement = _measure(_one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload)
    assert measurement.reason == reason and measurement.value is None
    assert verifier.evaluate(_one(), measurement) == verifier.INDETERMINATE


def test_pack_pass_with_out_of_range_value_is_still_fail(tmp_path: Path) -> None:
    payload = '{"value": 99.0, "unit": "1", "status": "PASS"}'
    measurement = _measure(_one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload)
    assert verifier.evaluate(_one(), measurement) == verifier.FAIL


def test_pack_reported_tool_missing_skips_only_an_optional_criterion(tmp_path: Path) -> None:
    payload = '{"status": "INDETERMINATE", "reason": "tool_missing"}'
    measurement = _measure(
        _one(), _repo(tmp_path, _criteria(_criterion())), "--json", payload, "--rc", "2"
    )
    assert measurement.reason == "tool_missing"
    optional = verifier.Criterion("c", "value", "1", "<=", 10.0, 0.0, "dummy", optional=True)
    assert verifier.evaluate(optional, measurement) == verifier.SKIPPED
    assert verifier.evaluate(_one(), measurement) == verifier.INDETERMINATE


def test_claim_fields_reach_the_receipt_and_default_to_the_criterion(tmp_path: Path) -> None:
    claimed = _criterion("rc.tau").replace(
        'method = "dummy"\n',
        'method = "dummy"\nclaim_id = "FX-RC-tau"\nclaim = "tau = RC in s"\nlayer = "1"\n',
    )
    repo = _repo(tmp_path, _criteria(claimed + _criterion("plain")))
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    first, second = receipt.entries
    assert (first["claim_id"], first["claim"], first["layer"]) == (
        "FX-RC-tau",
        "tau = RC in s",
        "1",
    )
    assert (second["claim_id"], second["claim"], second["layer"]) == ("plain", "", "")
    assert first["method"] == "dummy" and first["status"] == ""
    assert "C5T_ARTIFACT_ROOT=<input_tree>" in str(first["reproduce"])
    assert first["criterion_sha256"] != second["criterion_sha256"]


@pytest.mark.parametrize("extra", ['layer = "9"\n', "claim_id = 3\n", 'claim = ""\n'])
def test_invalid_claim_fields_are_rejected(tmp_path: Path, extra: str) -> None:
    repo = _repo(tmp_path, _criteria(_criterion() + extra))
    with pytest.raises(verifier.VerifierError) as excinfo:
        verifier.load_criteria(repo, _base(repo))
    assert excinfo.value.reason == "criteria_invalid"


def test_same_input_gives_the_same_receipt_bytes(tmp_path: Path) -> None:
    """Two runs on two copies (different temp paths, different commits): same bytes."""
    receipts = []
    for name in ("a", "b"):
        repo = _repo(tmp_path / name, _criteria(_criterion()))
        criteria = verifier.load_criteria(repo, _base(repo))
        receipts.append(verifier.run(criteria, base_root=repo, artifacts_root=repo))
    assert receipts[0].to_bytes() == receipts[1].to_bytes()
    assert receipts[0].to_event() == receipts[1].to_event()
    assert receipts[0].to_bytes() == verifier.canonical_bytes(json.loads(receipts[0].to_bytes()))


def test_one_input_byte_changes_the_input_hash(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    criteria = verifier.load_criteria(repo, _base(repo))
    before = verifier.run(criteria, base_root=repo, artifacts_root=repo)
    (repo / "calc.txt").write_text("x", encoding="utf-8")
    after = verifier.run(criteria, base_root=repo, artifacts_root=repo)
    assert before.input_sha256 != after.input_sha256
    assert before.entries == after.entries  # rows bind the criterion and tool, not the input


def test_real_receipt_validates_against_the_frozen_schema(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)), base_root=repo, artifacts_root=repo
    )
    event = receipt.to_event()
    assert receipt_schema.validate_receipt(event) == []
    assert event["receipt_sha256"] == hashlib.sha256(receipt.to_bytes()).hexdigest()
