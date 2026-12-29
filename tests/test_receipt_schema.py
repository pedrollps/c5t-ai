"""The one versioned schema: receipts v1 and v2, and the records once checked by hand."""

from __future__ import annotations

import hashlib

import pytest
from jsonschema import Draft202012Validator

from c5t.verification.loop import receipt_schema, verifier

SHA = "a" * 64
# Pinned: changing the schema file is a new version (B7/B8 read it).
SCHEMA_SHA256 = "43e027ad7da2a9caec8e096c4f4cd8cecc71c7ed134fd709637d7c0fa26affa1"


def _event() -> dict[str, object]:
    entry: dict[str, object] = {
        "criterion_id": "rc.tau",
        "claim_id": "FX-RC-tau",
        "claim": "tau = RC in s",
        "layer": "1",
        "method": "dummy",
        "tool_version": "",
        "argv": ["{python}", "tools/dummy.py"],
        "rc": 0,
        "value": 1.0,
        "unit": "1",
        "status": "",
        "verdict": verifier.PASS,
        "reason": "",
        "origin": "CITED",
        "criterion_sha256": SHA,
        "toolchain_sha256": SHA,
        "reproduce": "cd <base_tree> && C5T_ARTIFACT_ROOT=<input_tree> python x.py",
    }
    return verifier.Receipt(SHA, verifier.PASS, (entry,), SHA).to_event()


def test_schema_is_frozen_and_valid() -> None:
    raw = receipt_schema.SCHEMA_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == SCHEMA_SHA256
    assert receipt_schema.SCHEMA_VERSION == "2"
    Draft202012Validator.check_schema(receipt_schema.SCHEMA)
    defs = receipt_schema.SCHEMA["$defs"]
    assert defs["verdict"]["enum"] == list(verifier.VERDICTS)
    assert defs["row"]["properties"]["layer"]["enum"] == list(verifier.LAYERS)


def test_a_stored_v1_receipt_stays_valid_and_has_no_origin() -> None:
    event = _event()
    event["schema_version"] = "1"
    assert receipt_schema.validate_receipt(event)
    rows = event["results"]
    assert isinstance(rows, list)
    del rows[0]["origin"]
    assert receipt_schema.validate_receipt(event) == []
    event["schema_version"] = "2"
    assert receipt_schema.validate_receipt(event) == [
        "$.results[0]: 'origin' is a required property"
    ]


def test_a_valid_receipt_has_no_problems() -> None:
    event = _event()
    event["judge_source"] = "base"  # the intent event adds judge fields at the top level
    assert receipt_schema.validate_receipt(event) == []


def test_vacuous_receipt_is_valid() -> None:
    event = verifier.Receipt("", verifier.FAIL, ()).to_event()
    assert receipt_schema.validate_receipt(event) == []


@pytest.mark.parametrize("field", ["receipt_sha256", "input_sha256", "results", "aggregate"])
def test_missing_top_level_field_is_reported(field: str) -> None:
    event = _event()
    del event[field]
    assert receipt_schema.validate_receipt(event) == [f"$: {field!r} is a required property"]


@pytest.mark.parametrize("field", ["claim_id", "layer", "toolchain_sha256", "reproduce"])
def test_missing_row_field_is_reported(field: str) -> None:
    event = _event()
    rows = event["results"]
    assert isinstance(rows, list)
    del rows[0][field]
    assert receipt_schema.validate_receipt(event) == [
        f"$.results[0]: {field!r} is a required property"
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("verdict", "MAYBE"),
        ("layer", "9"),
        ("value", True),
        ("rc", 1.5),
        ("criterion_sha256", SHA + "\n"),
        ("argv", ["ok", 3]),
        ("duration_s", 0.1),
        ("origin", "guess"),
    ],
)
def test_bad_row_value_is_reported(field: str, value: object) -> None:
    event = _event()
    rows = event["results"]
    assert isinstance(rows, list)
    rows[0][field] = value
    problems = receipt_schema.validate_receipt(event)
    assert len(problems) == 1 and problems[0].startswith("$.results[0]")


def test_aggregate_cannot_be_indeterminate_and_root_must_be_an_object() -> None:
    event = _event()
    event["aggregate"] = verifier.INDETERMINATE
    assert receipt_schema.validate_receipt(event) == [
        "$.aggregate: 'INDETERMINATE' is not one of ['PASS', 'FAIL']"
    ]
    assert receipt_schema.validate_receipt([]) == ["$: [] is not of type 'object'"]


@pytest.mark.parametrize("kind", ["human", "agent", "system"])
def test_actor(kind: str) -> None:
    assert receipt_schema.problems("actor", {"kind": kind, "id": "owner"}) == []
    assert receipt_schema.problems("actor", {"kind": kind, "id": ""})
    assert receipt_schema.problems("actor", {"kind": "robot", "id": "x"})
