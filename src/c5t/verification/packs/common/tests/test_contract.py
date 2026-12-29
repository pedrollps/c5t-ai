"""Contract tests: the OracleResult type must be exactly what callers expect.

These tests pin the wire format, the status vocabulary, and the "a negative
verdict owes a reason" rule. They deliberately do not touch internals.
"""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from c5t.verification.packs.common import OracleResult, Status


def _full_result(**overrides: object) -> OracleResult:
    """A result that uses every field, for round-trip tests."""
    kwargs: dict[str, object] = {
        "check": "units.dimensions",
        "status": Status.PASS,
        "value": 9.81,
        "unit": "m/s**2",
        "tolerance": {"abs": 1e-9, "rel": 1e-6},
        "evidence": {"actual": "N", "expected": "kg*m/s**2"},
        "reason": None,
    }
    kwargs.update(overrides)
    return OracleResult(**kwargs)  # type: ignore[arg-type]


class TestStatus:
    def test_vocabulary_is_exactly_four_values(self) -> None:
        assert {s.value for s in Status} == {"PASS", "FAIL", "INDETERMINATE", "SKIPPED"}

    def test_no_inconclusive_status_exists(self) -> None:
        assert "INCONCLUSIVE" not in {s.name for s in Status}

    def test_status_is_a_str(self) -> None:
        assert isinstance(Status.PASS, str)
        assert Status.PASS == "PASS"  # noqa: S105 - public verdict label


class TestWireFormat:
    def test_to_dict_has_exactly_the_contract_keys(self) -> None:
        assert set(_full_result().to_dict()) == {
            "check",
            "status",
            "value",
            "unit",
            "tolerance",
            "evidence",
            "reason",
        }

    def test_to_dict_renders_status_as_plain_string(self) -> None:
        payload = _full_result().to_dict()
        assert payload["status"] == "PASS"
        assert type(payload["status"]) is str

    def test_to_dict_is_json_safe(self) -> None:
        json.dumps(_full_result().to_dict())

    def test_round_trip_preserves_every_field(self) -> None:
        original = _full_result()
        rebuilt = OracleResult.from_dict(original.to_dict())
        assert rebuilt == original
        assert rebuilt.to_dict() == original.to_dict()

    def test_round_trip_of_minimal_result(self) -> None:
        original = OracleResult(check="units.dimensions", status=Status.PASS)
        assert OracleResult.from_dict(original.to_dict()) == original

    def test_to_json_sorts_keys(self) -> None:
        text = _full_result().to_json()
        keys = [key for key in json.loads(text)]
        assert keys == sorted(keys)
        assert text.index('"check"') < text.index('"status"')

    def test_to_json_is_reparsable(self) -> None:
        original = _full_result()
        assert json.loads(original.to_json()) == original.to_dict()

    def test_to_json_is_deterministic(self) -> None:
        result = _full_result()
        assert result.to_json() == result.to_json()

    def test_to_dict_copies_tolerance(self) -> None:
        result = _full_result()
        payload = result.to_dict()
        payload["tolerance"]["abs"] = 1e9  # type: ignore[index]
        assert result.tolerance == {"abs": 1e-9, "rel": 1e-6}

    @pytest.mark.parametrize(
        ("status", "reason"),
        [
            (Status.PASS, None),
            (Status.FAIL, "dimensions differ"),
            (Status.INDETERMINATE, "unit not understood"),
            (Status.SKIPPED, "no artifact to check"),
        ],
    )
    def test_every_status_round_trips(self, status: Status, reason: str | None) -> None:
        original = OracleResult(check="units.dimensions", status=status, reason=reason)
        assert OracleResult.from_dict(original.to_dict()) == original
        assert original.to_dict()["status"] == status.value


class TestConstruction:
    def test_result_is_frozen(self) -> None:
        result = _full_result()
        with pytest.raises(FrozenInstanceError):
            result.check = "other"  # type: ignore[misc]

    def test_status_accepts_its_string_spelling(self) -> None:
        assert OracleResult(check="c", status="FAIL", reason="r").status is Status.FAIL

    def test_invalid_status_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="invalid status"):
            OracleResult(check="c", status="INCONCLUSIVE")

    def test_status_of_wrong_type_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="status must be"):
            OracleResult(check="c", status=1)  # type: ignore[arg-type]

    @pytest.mark.parametrize("status", [Status.FAIL, Status.INDETERMINATE, Status.SKIPPED])
    @pytest.mark.parametrize("reason", [None, "", "   "])
    def test_non_pass_status_requires_a_reason(self, status: Status, reason: str | None) -> None:
        with pytest.raises(ValueError, match="requires a non-empty reason"):
            OracleResult(check="c", status=status, reason=reason)

    def test_pass_may_omit_reason(self) -> None:
        assert OracleResult(check="c", status=Status.PASS).reason is None

    def test_pass_may_carry_a_reason(self) -> None:
        assert OracleResult(check="c", status=Status.PASS, reason="within tolerance").reason

    @pytest.mark.parametrize("check", ["", "   "])
    def test_check_must_be_non_empty(self, check: str) -> None:
        with pytest.raises(ValueError, match="check must be a non-empty str"):
            OracleResult(check=check, status=Status.PASS)

    def test_check_must_be_a_string(self) -> None:
        with pytest.raises(ValueError, match="check must be a non-empty str"):
            OracleResult(check=42, status=Status.PASS)  # type: ignore[arg-type]

    def test_unit_must_be_non_empty_when_present(self) -> None:
        with pytest.raises(ValueError, match="unit must be a non-empty str"):
            OracleResult(check="c", status=Status.PASS, unit="")

    def test_unit_must_be_a_string(self) -> None:
        with pytest.raises(ValueError, match="unit must be a str or None"):
            OracleResult(check="c", status=Status.PASS, unit=3)  # type: ignore[arg-type]

    def test_reason_must_be_a_string(self) -> None:
        with pytest.raises(ValueError, match="reason must be a str or None"):
            OracleResult(check="c", status=Status.PASS, reason=7)  # type: ignore[arg-type]

    def test_evidence_must_be_a_mapping(self) -> None:
        with pytest.raises(ValueError, match="evidence must be a dict or None"):
            OracleResult(check="c", status=Status.PASS, evidence=["x"])  # type: ignore[arg-type]


class TestTolerance:
    def test_tolerance_is_coerced_to_floats(self) -> None:
        result = OracleResult(check="c", status=Status.PASS, tolerance={"abs": 1})
        assert result.tolerance == {"abs": 1.0}
        assert isinstance(result.tolerance["abs"], float)

    def test_tolerance_must_be_a_mapping(self) -> None:
        with pytest.raises(ValueError, match="tolerance must be a dict or None"):
            OracleResult(check="c", status=Status.PASS, tolerance=[1.0])  # type: ignore[arg-type]

    def test_tolerance_rejects_non_string_keys(self) -> None:
        with pytest.raises(ValueError, match="tolerance keys"):
            OracleResult(check="c", status=Status.PASS, tolerance={1: 1.0})  # type: ignore[dict-item]

    def test_tolerance_rejects_boolean_values(self) -> None:
        with pytest.raises(ValueError, match="must be a number"):
            OracleResult(check="c", status=Status.PASS, tolerance={"abs": True})  # type: ignore[dict-item]

    def test_tolerance_rejects_non_numeric_values(self) -> None:
        with pytest.raises(ValueError, match="must be a number"):
            OracleResult(check="c", status=Status.PASS, tolerance={"abs": "1e-6"})  # type: ignore[dict-item]


class TestNonFinite:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_value_is_rejected(self, bad: float) -> None:
        with pytest.raises(ValueError, match="non-finite float at value"):
            OracleResult(check="c", status=Status.PASS, value=bad)

    def test_non_finite_nested_in_evidence_is_rejected(self) -> None:
        with pytest.raises(ValueError, match=r"non-finite float at evidence\.x\[0\]"):
            OracleResult(
                check="c",
                status=Status.PASS,
                evidence={"x": [float("nan")]},
            )

    def test_non_finite_tolerance_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-finite float at tolerance"):
            OracleResult(check="c", status=Status.PASS, tolerance={"abs": float("inf")})

    def test_non_string_key_in_evidence_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-string key"):
            OracleResult(check="c", status=Status.PASS, evidence={1: "x"})  # type: ignore[dict-item]


class TestFromDict:
    def test_non_mapping_input_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="expects a mapping"):
            OracleResult.from_dict(["not", "a", "mapping"])  # type: ignore[arg-type]

    def test_missing_key_is_reported(self) -> None:
        payload = _full_result().to_dict()
        del payload["unit"]
        with pytest.raises(ValueError, match="missing required key"):
            OracleResult.from_dict(payload)

    def test_unknown_key_is_reported(self) -> None:
        payload = _full_result().to_dict()
        payload["extra"] = 1
        with pytest.raises(ValueError, match="unknown key"):
            OracleResult.from_dict(payload)

    def test_invalid_status_is_rejected(self) -> None:
        payload = _full_result().to_dict()
        payload["status"] = "MAYBE"
        with pytest.raises(ValueError, match="invalid status"):
            OracleResult.from_dict(payload)

    def test_non_string_check_is_rejected(self) -> None:
        payload = _full_result().to_dict()
        payload["check"] = 5
        with pytest.raises(ValueError, match="check must be a str"):
            OracleResult.from_dict(payload)

    def test_non_mapping_tolerance_is_rejected(self) -> None:
        payload = _full_result().to_dict()
        payload["tolerance"] = 1.0
        with pytest.raises(ValueError, match="tolerance must be a mapping"):
            OracleResult.from_dict(payload)

    def test_non_mapping_evidence_is_rejected(self) -> None:
        payload = _full_result().to_dict()
        payload["evidence"] = "x"
        with pytest.raises(ValueError, match="evidence must be a mapping"):
            OracleResult.from_dict(payload)

    def test_status_requiring_reason_is_still_enforced(self) -> None:
        payload = _full_result().to_dict()
        payload["status"] = "FAIL"
        payload["reason"] = None
        with pytest.raises(ValueError, match="requires a non-empty reason"):
            OracleResult.from_dict(payload)


class TestJsonSafety:
    """A result must survive ``json.dumps`` at construction, not only at ``to_json``.

    ``to_json`` used to be the first place a ``Path`` or a ``set`` surfaced as a
    ``TypeError`` — long after the check that produced it returned. The contract
    therefore validates the JSON-safety of ``value``, ``tolerance`` and
    ``evidence`` up front, and names the offending field when it refuses.
    """

    def test_path_in_value_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="value is not JSON-safe"):
            OracleResult(check="c", status=Status.PASS, value=Path("artifact.tex"))

    def test_set_in_value_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="value is not JSON-safe"):
            OracleResult(check="c", status=Status.PASS, value={"a", "b"})

    def test_arbitrary_object_in_value_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="value is not JSON-safe"):
            OracleResult(check="c", status=Status.PASS, value=object())

    def test_bytes_in_value_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="value is not JSON-safe"):
            OracleResult(check="c", status=Status.PASS, value=b"raw")

    def test_path_nested_in_evidence_is_rejected_and_names_the_path(self) -> None:
        with pytest.raises(ValueError, match=r"evidence is not JSON-safe.*evidence\.artifact"):
            OracleResult(
                check="c",
                status=Status.PASS,
                evidence={"artifact": Path("main.tex")},
            )

    def test_set_nested_in_evidence_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="evidence is not JSON-safe"):
            OracleResult(check="c", status=Status.PASS, evidence={"labels": {"eq:1", "eq:2"}})

    def test_set_nested_in_a_list_in_evidence_is_rejected(self) -> None:
        with pytest.raises(ValueError, match=r"evidence is not JSON-safe.*items\[0\]"):
            OracleResult(check="c", status=Status.PASS, evidence={"items": [{1, 2}]})

    def test_tolerance_cannot_carry_a_json_unsafe_value(self) -> None:
        # tolerance is coerced to floats, so the JSON check is a backstop; the
        # contract must still refuse rather than defer the failure to to_json.
        with pytest.raises(ValueError, match="tolerance"):
            OracleResult(
                check="c",
                status=Status.PASS,
                tolerance={"abs": Path("x")},  # type: ignore[dict-item]
            )

    def test_json_safe_value_is_accepted(self) -> None:
        result = OracleResult(
            check="c",
            status=Status.PASS,
            value={"nested": [1, 2.5, None, True, "text"], "t": (1, 2)},
        )
        json.dumps(result.to_dict(), allow_nan=False)

    def test_json_safe_evidence_with_unicode_and_tuples_is_accepted(self) -> None:
        result = OracleResult(
            check="c",
            status=Status.PASS,
            evidence={"labels": ("eq:1", "eq:2"), "title": "Dinâmica"},
        )
        assert json.loads(result.to_json())["evidence"]["title"] == "Dinâmica"
