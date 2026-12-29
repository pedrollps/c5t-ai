"""Runner tests: one generic guard turns *any* raised exception into a verdict.

The point of ``run_check`` is that a check's failure mode is part of its
contract: an exception must never escape to the caller as a traceback, and the
INDETERMINATE it becomes must name the error well enough to debug it. These
tests use real exceptions (ZeroDivisionError, ValueError) and one custom type,
never mocks.
"""

from __future__ import annotations

import json

import pytest

from c5t.verification.packs.common import OracleResult, Status, run_check


class PlateError(Exception):
    """A domain error the runner has never heard of."""


def _passing(actual: str, expected: str = "N") -> OracleResult:
    """A check that succeeds and echoes its arguments into evidence."""
    return OracleResult(
        check="units.dimensions",
        status=Status.PASS,
        evidence={"actual": actual, "expected": expected},
    )


class TestRunCheckSuccess:
    def test_a_successful_check_is_returned_unchanged(self) -> None:
        result = run_check("units.dimensions", _passing, "N")
        assert result == _passing("N")
        assert result.status is Status.PASS

    def test_arguments_reach_the_check(self) -> None:
        result = run_check("units.dimensions", _passing, "N", expected="J")
        assert result.evidence == {"actual": "N", "expected": "J"}

    def test_the_check_wins_the_check_field(self) -> None:
        # The caller's check_id is a label for the run, not a rewrite of the
        # result: the returned result is the one fn built, byte for byte.
        result = run_check("runner.local_name", _passing, "N")
        assert result.check == "units.dimensions"

    def test_a_failing_check_keeps_its_fail_status(self) -> None:
        def failing() -> OracleResult:
            return OracleResult(check="units.dimensions", status=Status.FAIL, reason="N vs J")

        result = run_check("units.dimensions", failing)
        assert result.status is Status.FAIL
        assert result.reason == "N vs J"


class TestRunCheckException:
    def test_zero_division_becomes_indeterminate(self) -> None:
        def divide() -> OracleResult:
            return OracleResult(check="x", status=Status.PASS, value=1 / 0)

        result = run_check("physics.scale", divide)
        assert result.status is Status.INDETERMINATE
        assert result.check == "physics.scale"
        assert result.reason is not None and "ZeroDivisionError" in result.reason

    def test_zero_division_evidence_names_the_error_type_and_message(self) -> None:
        def divide() -> OracleResult:
            return OracleResult(check="x", status=Status.PASS, value=1 / 0)

        evidence = run_check("physics.scale", divide).evidence
        assert evidence is not None
        assert evidence["error"] == "ZeroDivisionError"
        assert "division by zero" in str(evidence["message"])

    def test_value_error_is_caught_too(self) -> None:
        def parse() -> OracleResult:
            raise ValueError("unit 'furlong' is not understood")

        result = run_check("units.parse", parse)
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence["error"] == "ValueError"
        assert "furlong" in str(result.evidence["message"])

    def test_a_custom_exception_type_is_caught(self) -> None:
        def plate() -> OracleResult:
            raise PlateError("no plate found at read 0042")

        result = run_check("ecvt.plate", plate)
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence["error"] == "PlateError"
        assert "read 0042" in str(result.evidence["message"])

    def test_a_check_that_raises_a_base_exception_is_not_swallowed(self) -> None:
        # KeyboardInterrupt/SystemExit are not check failures: a runner that
        # eats them makes Ctrl-C and sys.exit stop working.
        def interrupt() -> OracleResult:
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            run_check("units.dimensions", interrupt)

    def test_bad_arguments_are_reported_as_indeterminate_not_type_error(self) -> None:
        def takes_one(value: str) -> OracleResult:
            return OracleResult(check="x", status=Status.PASS, value=value)

        result = run_check("units.dimensions", takes_one)
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence["error"] == "TypeError"

    @pytest.mark.parametrize("error_type", [RuntimeError, KeyError, OSError, ZeroDivisionError])
    def test_every_exception_type_lands_in_the_same_shape(
        self, error_type: type[Exception]
    ) -> None:
        def boom() -> OracleResult:
            raise error_type("nope")

        result = run_check("any.check", boom)
        assert result.status is Status.INDETERMINATE
        assert set(result.to_dict()) == {
            "check",
            "status",
            "value",
            "unit",
            "tolerance",
            "evidence",
            "reason",
        }
        assert result.evidence is not None
        assert result.evidence["error"] == error_type.__name__


class TestRunCheckResultShape:
    def test_indeterminate_result_always_carries_a_reason(self) -> None:
        def boom() -> OracleResult:
            raise RuntimeError("x")

        assert run_check("any.check", boom).reason

    def test_result_is_json_safe(self) -> None:
        def boom() -> OracleResult:
            raise ValueError("x")

        json.dumps(run_check("any.check", boom).to_dict(), allow_nan=False)

    def test_result_survives_the_dict_round_trip(self) -> None:
        def boom() -> OracleResult:
            raise PlateError("x")

        result = run_check("any.check", boom)
        assert OracleResult.from_dict(result.to_dict()) == result

    def test_empty_check_id_is_refused(self) -> None:
        with pytest.raises(ValueError, match="check_id"):
            run_check("  ", _passing, "N")

    def test_non_callable_fn_is_refused(self) -> None:
        with pytest.raises(ValueError, match="callable"):
            run_check("any.check", "not a function")  # type: ignore[arg-type]

    def test_a_check_returning_a_non_result_is_indeterminate(self) -> None:
        def wrong() -> object:
            return {"status": "PASS"}

        result = run_check("units.dimensions", wrong)
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence["error"] == "TypeError"
        assert "OracleResult" in str(result.evidence["message"])

    def test_a_check_returning_none_is_indeterminate(self) -> None:
        def wrong() -> object:
            return None

        result = run_check("units.dimensions", wrong)
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert "OracleResult" in str(result.evidence["message"])


def test_run_check_is_exported_from_the_package() -> None:
    import c5t.verification.packs.common

    assert "run_check" in c5t.verification.packs.common.__all__
    assert c5t.verification.packs.common.run_check is run_check
