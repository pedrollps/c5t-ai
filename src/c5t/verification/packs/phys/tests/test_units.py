"""Unit-check tests: dimensionality is the question, not scale.

Pint is used as-is; nothing here is stubbed or patched.
"""

from __future__ import annotations

import json

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import check_dimensions
from c5t.verification.packs.phys.units import CHECK_ID


class TestPassingChecks:
    def test_newton_equals_its_base_units(self) -> None:
        result = check_dimensions("N", "kg*m/s**2")
        assert result.status is Status.PASS
        assert result.reason is None

    @pytest.mark.parametrize(
        ("actual", "expected"),
        [
            ("mm", "m"),
            ("ms", "s"),
            ("kJ", "J"),
            ("degC", "K"),
        ],
    )
    def test_same_dimension_different_scale_passes(self, actual: str, expected: str) -> None:
        assert check_dimensions(actual, expected).status is Status.PASS

    def test_millimetre_vs_metre_is_a_dimension_match_not_a_scale_match(self) -> None:
        result = check_dimensions("mm", "m")
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert (
            result.evidence["actual_dimensionality"] == result.evidence["expected_dimensionality"]
        )

    def test_expression_order_does_not_matter(self) -> None:
        assert check_dimensions("m*kg/s**2", "kg*m/s**2").status is Status.PASS

    def test_litre_matches_cubic_metre(self) -> None:
        assert check_dimensions("L", "m**3").status is Status.PASS

    def test_dimensionless_matches_dimensionless(self) -> None:
        assert check_dimensions("rad", "1").status is Status.PASS

    def test_fractional_exponents_are_compared_as_dimensions(self) -> None:
        # sqrt(length) is a real dimensionality, and its rendering must not
        # collapse to an integer exponent.
        result = check_dimensions("m**0.5", "m**0.5")
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["actual_dimensionality"] == "[length] ** 0.5"

    def test_fractional_exponent_failure_is_rendered_precisely(self) -> None:
        result = check_dimensions("m**0.5", "m")
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "[length] ** 0.5" in result.reason

    def test_negative_exponent_renders_as_a_quotient(self) -> None:
        result = check_dimensions("N", "kg*m/s**2")
        assert result.evidence is not None
        assert "/" in result.evidence["actual_dimensionality"]


class TestFailingChecks:
    def test_newton_vs_joule_fails(self) -> None:
        result = check_dimensions("N", "J")
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "dimension mismatch" in result.reason

    def test_failure_evidence_names_both_dimensions(self) -> None:
        result = check_dimensions("N", "J")
        assert result.evidence is not None
        assert result.evidence["actual"] == "N"
        assert result.evidence["expected"] == "J"
        assert (
            result.evidence["actual_dimensionality"] != result.evidence["expected_dimensionality"]
        )

    def test_failure_evidence_is_a_string_rendering(self) -> None:
        result = check_dimensions("N", "J")
        assert result.evidence is not None
        assert isinstance(result.evidence["actual_dimensionality"], str)
        assert isinstance(result.evidence["expected_dimensionality"], str)

    def test_dimensionless_vs_length_fails(self) -> None:
        assert check_dimensions("1", "m").status is Status.FAIL


class TestIndeterminateChecks:
    def test_unknown_unit_is_indeterminate(self) -> None:
        result = check_dimensions("flurbles", "m")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "could not parse" in result.reason

    def test_unknown_unit_evidence_names_the_field_and_input(self) -> None:
        result = check_dimensions("flurbles", "m")
        assert result.evidence is not None
        errors = result.evidence["parse_errors"]
        assert isinstance(errors, list)
        assert errors[0]["field"] == "actual"
        assert errors[0]["input"] == "flurbles"
        assert isinstance(errors[0]["error"], str)

    @pytest.mark.parametrize(("actual", "expected"), [("", "m"), ("m", ""), ("", "")])
    def test_empty_expression_is_indeterminate(self, actual: str, expected: str) -> None:
        result = check_dimensions(actual, expected)
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None

    @pytest.mark.parametrize(("actual", "expected"), [("   ", "m"), ("m", "\t")])
    def test_whitespace_only_expression_is_indeterminate(self, actual: str, expected: str) -> None:
        assert check_dimensions(actual, expected).status is Status.INDETERMINATE

    @pytest.mark.parametrize(("actual", "expected"), [(None, "m"), ("m", 3.0), (5, 7)])
    def test_non_string_input_is_indeterminate(self, actual: object, expected: object) -> None:
        result = check_dimensions(actual, expected)  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["parse_errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "not a string"

    def test_both_bad_inputs_are_reported_together(self) -> None:
        result = check_dimensions("", "flurbles")
        assert result.evidence is not None
        errors = result.evidence["parse_errors"]
        assert isinstance(errors, list)
        assert {err["field"] for err in errors} == {"actual", "expected"}

    def test_indeterminate_never_raises(self) -> None:
        # The point of the status: bad input is data, not an exception.
        for actual, expected in [("", ""), ("(((", ")"), ("m", "nope")]:
            assert check_dimensions(actual, expected).status is Status.INDETERMINATE

    def test_malformed_expression_is_indeterminate(self) -> None:
        assert check_dimensions("m**", "m").status is Status.INDETERMINATE


class TestResultShape:
    def test_check_id_is_stable(self) -> None:
        assert CHECK_ID == "units.dimensions"
        assert check_dimensions("N", "N").check == "units.dimensions"

    def test_evidence_carries_the_inputs(self) -> None:
        result = check_dimensions("N", "kg*m/s**2")
        assert result.evidence is not None
        assert result.evidence["actual"] == "N"
        assert result.evidence["expected"] == "kg*m/s**2"

    def test_result_serialises_to_json(self) -> None:
        text = check_dimensions("N", "J").to_json()
        payload = json.loads(text)
        assert payload["check"] == "units.dimensions"
        assert payload["status"] == "FAIL"

    @pytest.mark.parametrize("actual,expected", [("N", "kg*m/s**2"), ("N", "J"), ("", "m")])
    def test_every_status_is_json_safe(self, actual: str, expected: str) -> None:
        json.dumps(check_dimensions(actual, expected).to_dict(), allow_nan=False)


class TestHostileInput:
    """Inputs that used to escape as exceptions, or to poison ``to_json``.

    Two separate defects lived here: Pint raises ``ZeroDivisionError`` (not a
    ``PintError``) for ``m / 0``, and a non-string argument was copied verbatim
    into ``evidence`` so ``to_json`` blew up later on a non-serialisable object.
    """

    @pytest.mark.parametrize("actual", ["m / 0", "m/0", "m / (0)"])
    def test_division_by_zero_is_indeterminate(self, actual: str) -> None:
        result = check_dimensions(actual, "m")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "could not parse" in result.reason

    def test_division_by_zero_on_the_expected_side_is_indeterminate(self) -> None:
        result = check_dimensions("m", "s / 0")
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["parse_errors"]
        assert isinstance(errors, list)
        assert errors[0]["field"] == "expected"
        assert errors[0]["error"] == "ZeroDivisionError"

    def test_division_by_zero_never_raises(self) -> None:
        # The check batches inputs; one hostile expression must not stop the batch.
        for expr in ["m / 0", "0 / 0", "m / (1 - 1)"]:
            assert check_dimensions(expr, "m").status is Status.INDETERMINATE

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), None, 5, 2.5])
    def test_non_string_input_does_not_put_the_raw_object_in_evidence(self, bad: object) -> None:
        result = check_dimensions(bad, "m")  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["parse_errors"]
        assert isinstance(errors, list)
        error = errors[0]
        assert error["input_type"] == type(bad).__name__
        # The raw object must never travel in evidence: repr() is always a str.
        assert isinstance(error["input_repr"], str)
        assert "input" not in error

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_nan_and_inf_are_indeterminate_and_json_safe(self, bad: float) -> None:
        result = check_dimensions(bad, "m")  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        payload = json.loads(result.to_json())
        assert payload["status"] == "INDETERMINATE"

    def test_nan_on_the_expected_side_is_json_safe(self) -> None:
        result = check_dimensions("m", float("nan"))  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        json.dumps(result.to_dict(), allow_nan=False)

    def test_evidence_keeps_the_text_inputs_as_strings(self) -> None:
        # The safe rendering must not replace the readable inputs on the happy path.
        result = check_dimensions("N", "J")
        assert result.evidence is not None
        assert result.evidence["actual"] == "N"
        assert result.evidence["expected"] == "J"

    def test_non_string_evidence_renders_a_readable_input_field(self) -> None:
        result = check_dimensions(3.5, "m")  # type: ignore[arg-type]
        assert result.evidence is not None
        errors = result.evidence["parse_errors"]
        assert isinstance(errors, list)
        assert errors[0]["input_repr"] == "3.5"
