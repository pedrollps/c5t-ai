"""Margin tests: the verdict follows the measured margin, not a guess.

Coefficients are descending powers of ``s``; every expected number here was
read off ``control 0.10.2``'s ``margin`` on the same machine, then asserted
with a small tolerance so a legitimate numerical difference in a different
SciPy build does not flip a boundary test.
"""

from __future__ import annotations

import json
import math

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.control import check_gain_margin, check_phase_margin
from c5t.verification.packs.control.margins import GAIN_MARGIN_CHECK_ID, PHASE_MARGIN_CHECK_ID

# Caller-declared tolerances: the checks have no defaults for these.
STABILITY_TOL = 1e-9
IMAG_TOL = 1e-12

# 2 / (s + 1)^3: gain margin 12.041 dB, phase margin 67.598 deg.
THIRD_ORDER_NUM = [2]
THIRD_ORDER_DEN = [1, 3, 3, 1]
THIRD_ORDER_GAIN_DB = 12.041199826559252
THIRD_ORDER_PHASE_DEG = 67.59806636719094

# 10 / (s + 1)^2: phase crossover 3 rad/s with the gain already below 0 dB,
# so the gain margin is infinite; the gain crossover exists, so the phase
# margin is finite.
SECOND_ORDER_NUM = [10]
SECOND_ORDER_DEN = [1, 2, 1]
SECOND_ORDER_PHASE_DEG = 36.86989764584402


class TestGainMarginPass:
    def test_third_order_passes_a_margin_below_its_own(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.PASS
        assert result.reason is None
        assert result.unit == "dB"

    def test_measured_gain_margin_is_reported(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert isinstance(result.value, float)
        assert result.value == pytest.approx(THIRD_ORDER_GAIN_DB, abs=1e-6)

    def test_evidence_carries_the_requirement_and_the_comparison(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.evidence is not None
        assert result.evidence["required_db"] == 10
        assert result.evidence["comparison"] == "gain_margin_db >= required_db"
        assert result.evidence["numerator"] == THIRD_ORDER_NUM
        assert result.evidence["denominator"] == THIRD_ORDER_DEN

    def test_evidence_reports_degrees_and_crossovers(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.evidence is not None
        margins = result.evidence["margins"]
        assert isinstance(margins, dict)
        assert margins["gain_linear"] == pytest.approx(4.0, rel=1e-9)
        assert margins["phase_deg"] == pytest.approx(THIRD_ORDER_PHASE_DEG, abs=1e-9)
        assert margins["gain_crossover_frequency"] == pytest.approx(1.7320508075688776, rel=1e-9)

    def test_boundary_equal_requirement_passes(self) -> None:
        # The comparison is >=, with a 1e-9 absolute tolerance for the last bit.
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=THIRD_ORDER_GAIN_DB,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.PASS

    def test_negative_requirement_passes_a_positive_margin(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=-3,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.PASS

    def test_infinite_gain_margin_passes_any_finite_requirement(self) -> None:
        result = check_gain_margin(
            SECOND_ORDER_NUM,
            SECOND_ORDER_DEN,
            required_db=999,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["infinite_gain_margin"] is True
        assert result.value is None

    def test_infinite_gain_margin_is_spelled_not_serialised_as_infinity(self) -> None:
        result = check_gain_margin(
            SECOND_ORDER_NUM,
            SECOND_ORDER_DEN,
            required_db=999,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.evidence is not None
        margins = result.evidence["margins"]
        assert isinstance(margins, dict)
        assert margins["gain_linear"] == "inf"
        json.dumps(result.to_dict(), allow_nan=False)


class TestGainMarginFail:
    def test_margin_below_the_requirement_fails(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=13,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "below the required" in result.reason

    def test_failing_value_is_the_measured_margin(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=13,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert isinstance(result.value, float)
        assert result.value == pytest.approx(THIRD_ORDER_GAIN_DB, abs=1e-6)

    def test_boundary_just_above_the_margin_fails(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=THIRD_ORDER_GAIN_DB + 1e-6,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.FAIL

    def test_negative_gain_margin_fails_a_zero_requirement(self) -> None:
        # (s + 2)/(s^2 - 1): -6.02 dB. The margin is real even though the
        # plant is unstable; the check judges the number, not the plant.
        result = check_gain_margin(
            [1, 2], [1, 0, -1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.FAIL
        assert isinstance(result.value, float)
        assert result.value == pytest.approx(-6.020599913279624, abs=1e-9)

    def test_zero_gain_margin_is_a_marginal_closed_loop(self) -> None:
        # (s + 1)/(s - 1): gain margin exactly 0 dB means a closed-loop pole at
        # s = 0, so stability is undecidable and no margin is reported.
        result = check_gain_margin(
            [1, 1], [1, -1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.value is None
        assert result.evidence is not None
        assert result.evidence["closed_loop_poles"] == [[0.0, 0.0]]
        assert "margins" not in result.evidence


class TestPhaseMarginPass:
    def test_third_order_passes_a_margin_below_its_own(self) -> None:
        result = check_phase_margin(
            THIRD_ORDER_NUM, THIRD_ORDER_DEN, required_deg=60, stability_tol=STABILITY_TOL
        )
        assert result.status is Status.PASS
        assert result.reason is None
        assert result.unit == "deg"

    def test_measured_phase_margin_is_reported(self) -> None:
        result = check_phase_margin(
            THIRD_ORDER_NUM, THIRD_ORDER_DEN, required_deg=60, stability_tol=STABILITY_TOL
        )
        assert isinstance(result.value, float)
        assert result.value == pytest.approx(THIRD_ORDER_PHASE_DEG, abs=1e-6)

    def test_evidence_carries_the_comparison_and_tolerance(self) -> None:
        result = check_phase_margin(
            THIRD_ORDER_NUM, THIRD_ORDER_DEN, required_deg=60, stability_tol=STABILITY_TOL
        )
        assert result.evidence is not None
        assert result.evidence["required_deg"] == 60
        assert result.evidence["comparison"] == "phase_margin_deg >= required_deg"
        tolerance = result.evidence["tolerance"]
        assert isinstance(tolerance, dict)
        assert tolerance["abs"] == 1e-9

    def test_second_order_margin_is_finite(self) -> None:
        result = check_phase_margin(
            SECOND_ORDER_NUM, SECOND_ORDER_DEN, required_deg=30, stability_tol=STABILITY_TOL
        )
        assert result.status is Status.PASS
        assert isinstance(result.value, float)
        assert result.value == pytest.approx(SECOND_ORDER_PHASE_DEG, abs=1e-9)

    def test_boundary_equal_requirement_passes(self) -> None:
        result = check_phase_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_deg=THIRD_ORDER_PHASE_DEG,
            stability_tol=STABILITY_TOL,
        )
        assert result.status is Status.PASS


class TestPhaseMarginFail:
    def test_margin_below_the_requirement_fails(self) -> None:
        result = check_phase_margin(
            THIRD_ORDER_NUM, THIRD_ORDER_DEN, required_deg=70, stability_tol=STABILITY_TOL
        )
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "below the required" in result.reason

    def test_negative_phase_margin_loop_fails_on_stability_first(self) -> None:
        # 2/(s - 1)^2 has a phase margin of -90 deg, but its closed loop
        # s^2 - 2 s + 3 is unstable: the verdict is the instability.
        result = check_phase_margin([2], [1, -2, 1], required_deg=0, stability_tol=STABILITY_TOL)
        assert result.status is Status.FAIL
        assert result.value is None
        assert result.reason is not None
        assert "closed loop is unstable" in result.reason

    def test_boundary_just_above_the_margin_fails(self) -> None:
        result = check_phase_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_deg=THIRD_ORDER_PHASE_DEG + 1e-6,
            stability_tol=STABILITY_TOL,
        )
        assert result.status is Status.FAIL


class TestPhaseMarginInfinite:
    def test_unity_gain_touch_without_crossover_is_indeterminate(self) -> None:
        # 1/(s + 1): |L(j0)| = 1 exactly, so the loop is neither strictly
        # below nor strictly above unity gain.
        result = check_phase_margin([1], [1, 1], required_deg=60, stability_tol=STABILITY_TOL)
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "no gain crossover" in result.reason
        assert result.evidence is not None
        assert result.evidence["probe_loop_gain"] == pytest.approx(1.0)

    def test_small_gain_loop_has_an_infinite_phase_margin(self) -> None:
        # 0.5/(s + 1): |L| <= 0.5 everywhere, closed loop pole at -1.5.
        result = check_phase_margin([0.5], [1, 1], required_deg=60, stability_tol=STABILITY_TOL)
        assert result.status is Status.PASS
        assert result.value is None
        assert result.unit == "deg"
        assert result.evidence is not None
        assert result.evidence["infinite_phase_margin"] is True
        assert result.evidence["phase_margin_deg"] is None
        assert result.evidence["probe_loop_gain"] == pytest.approx(0.5)
        json.dumps(result.to_dict(), allow_nan=False)

    def test_discrete_small_gain_loop_has_an_infinite_phase_margin(self) -> None:
        # 0.25/(z - 0.5), dt = 0.1: |L| <= 0.5 on the unit circle.
        result = check_phase_margin(
            [0.25], [1, -0.5], required_deg=60, stability_tol=STABILITY_TOL, dt=0.1
        )
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["infinite_phase_margin"] is True

    def test_loop_gain_above_one_everywhere_is_undefined(self) -> None:
        # (2 s + 4)/(s + 1): |L| runs from 4 down to 2, never crossing 1; the
        # probe at s = 0 reads 4.
        result = check_phase_margin([2, 4], [1, 1], required_deg=30, stability_tol=STABILITY_TOL)
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "|L| > 1 at every frequency" in result.reason
        assert result.evidence is not None
        assert result.evidence["probe_loop_gain"] == pytest.approx(4.0)

    def test_infinite_phase_margin_is_spelled_in_evidence(self) -> None:
        result = check_phase_margin([1], [1, 1], required_deg=60, stability_tol=STABILITY_TOL)
        assert result.evidence is not None
        margins = result.evidence["margins"]
        assert isinstance(margins, dict)
        assert margins["phase_deg"] == "inf"

    def test_pure_gain_has_no_crossover_either(self) -> None:
        assert (
            check_phase_margin([5], [1], required_deg=10, stability_tol=STABILITY_TOL).status
            is Status.INDETERMINATE
        )


class TestInvalidInput:
    @pytest.mark.parametrize("bad", [True, False])
    def test_bool_coefficient_is_indeterminate(self, bad: bool) -> None:
        result = check_gain_margin(
            [bad], [1, 1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "invalid" in result.reason

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_coefficient_is_indeterminate(self, bad: float) -> None:
        result = check_phase_margin([bad], [1, 1], required_deg=0, stability_tol=STABILITY_TOL)
        assert result.status is Status.INDETERMINATE

    def test_empty_numerator_is_indeterminate(self) -> None:
        result = check_gain_margin(
            [], [1, 1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "empty coefficient sequence"

    def test_empty_denominator_is_indeterminate(self) -> None:
        assert (
            check_phase_margin([1], [], required_deg=0, stability_tol=STABILITY_TOL).status
            is Status.INDETERMINATE
        )

    def test_ragged_denominator_is_rejected_as_a_sequence_entry(self) -> None:
        # A coefficient list is flat: a nested list is not a number.
        result = check_gain_margin(
            [1], [[1], [2]], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "not a real number"

    @pytest.mark.parametrize("bad", [None, "1,2", 3, {"a": 1}])
    def test_non_sequence_is_indeterminate(self, bad: object) -> None:
        result = check_gain_margin(
            bad, [1, 1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence["numerator_repr"] == repr(bad)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), None, "3", True])
    def test_invalid_requirement_is_indeterminate(self, bad: object) -> None:
        result = check_gain_margin(
            [2], [1, 3, 3, 1], required_db=bad, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.reason == "invalid required_db"

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), None, "60", True])
    def test_invalid_phase_requirement_is_indeterminate(self, bad: object) -> None:
        result = check_phase_margin(
            [2], [1, 3, 3, 1], required_deg=bad, stability_tol=STABILITY_TOL
        )  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.reason == "invalid required_deg"
        assert result.evidence is not None
        assert result.evidence["required_deg_repr"] == repr(bad)

    def test_phase_margin_reports_a_python_control_failure(self) -> None:
        result = check_phase_margin([1e300], [1e300], required_deg=0, stability_tol=STABILITY_TOL)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "python-control could not compute margins"
        assert result.evidence is not None
        assert isinstance(result.evidence["margin_errors"], dict)

    def test_zero_denominator_polynomial_is_indeterminate(self) -> None:
        result = check_gain_margin(
            [1], [0, 0], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "zero polynomial" in result.reason

    def test_improper_transfer_function_is_indeterminate(self) -> None:
        # A margin is defined for a proper transfer function; s is not.
        result = check_gain_margin(
            [1, 1], [1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "improper" in result.reason

    def test_improper_is_rejected_before_python_control_runs(self) -> None:
        result = check_gain_margin(
            [2, 0, 1], [1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.evidence is not None
        assert result.evidence["numerator_degree"] == 2
        assert result.evidence["denominator_degree"] == 0

    def test_python_control_failure_is_indeterminate_and_reports_the_error(self) -> None:
        # 1e308 coefficients are finite, pass validation, and then blow up
        # inside python-control (LinAlgError on an inf in the response). The
        # check must turn that into a verdict, not a traceback.
        result = check_gain_margin(
            [1e308], [1e308, 1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        margin_errors = result.evidence["margin_errors"]
        assert isinstance(margin_errors, dict)
        assert margin_errors["error"] in {"LinAlgError", "ValueError", "FloatingPointError"}
        json.dumps(result.to_dict(), allow_nan=False)

    def test_zero_denominator_polynomial_still_reports_an_error(self) -> None:
        result = check_gain_margin(
            [1], [0], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "zero denominator"

    def test_does_not_raise_on_any_bad_input(self) -> None:
        bad_pairs = [
            ([], []),
            ([float("nan")], [1, 1]),
            ([True], [1, 1]),
            ([1], [[2]]),
            ([1], [float("inf"), 1]),
            (None, None),
        ]
        for numerator, denominator in bad_pairs:
            assert (
                check_gain_margin(
                    numerator,
                    denominator,
                    required_db=1,
                    stability_tol=STABILITY_TOL,
                    imag_tol=IMAG_TOL,
                ).status
                is Status.INDETERMINATE
            )
            assert (
                check_phase_margin(
                    numerator, denominator, required_deg=1, stability_tol=STABILITY_TOL
                ).status
                is Status.INDETERMINATE
            )

    def test_float_nan_in_evidence_repr_is_a_string(self) -> None:
        result = check_gain_margin(
            [float("nan")], [1, 1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert isinstance(errors[0]["value"], str)
        json.dumps(result.to_dict(), allow_nan=False)


class TestResultShape:
    def test_check_ids_are_stable(self) -> None:
        assert GAIN_MARGIN_CHECK_ID == "control.gain_margin"
        assert PHASE_MARGIN_CHECK_ID == "control.phase_margin"
        assert check_gain_margin(
            [2], [1, 3, 3, 1], required_db=10, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        ).check == ("control.gain_margin")
        assert check_phase_margin(
            [2], [1, 3, 3, 1], required_deg=60, stability_tol=STABILITY_TOL
        ).check == ("control.phase_margin")

    @pytest.mark.parametrize(
        ("numerator", "denominator", "gain_db", "phase_deg"),
        [
            (THIRD_ORDER_NUM, THIRD_ORDER_DEN, 10, 60),
            (THIRD_ORDER_NUM, THIRD_ORDER_DEN, 13, 70),
            (SECOND_ORDER_NUM, SECOND_ORDER_DEN, 999, 30),
            ([1], [1, 1], 0, 60),
            ([1, 2], [1, 0, -1], 0, 0),
        ],
    )
    def test_every_status_serialises_to_json(
        self,
        numerator: list[float],
        denominator: list[float],
        gain_db: float,
        phase_deg: float,
    ) -> None:
        for result in (
            check_gain_margin(
                numerator,
                denominator,
                required_db=gain_db,
                stability_tol=STABILITY_TOL,
                imag_tol=IMAG_TOL,
            ),
            check_phase_margin(
                numerator, denominator, required_deg=phase_deg, stability_tol=STABILITY_TOL
            ),
        ):
            payload = json.loads(result.to_json())
            json.dumps(payload, allow_nan=False)
            assert payload["check"] in {GAIN_MARGIN_CHECK_ID, PHASE_MARGIN_CHECK_ID}

    def test_two_runs_are_identical(self) -> None:
        first = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        second = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert first.to_dict() == second.to_dict()
        assert first.to_json() == second.to_json()

    def test_phase_two_runs_are_identical(self) -> None:
        first = check_phase_margin(
            THIRD_ORDER_NUM, THIRD_ORDER_DEN, required_deg=60, stability_tol=STABILITY_TOL
        )
        second = check_phase_margin(
            THIRD_ORDER_NUM, THIRD_ORDER_DEN, required_deg=60, stability_tol=STABILITY_TOL
        )
        assert first.to_dict() == second.to_dict()

    def test_integer_coefficients_are_accepted(self) -> None:
        result = check_gain_margin(
            (2,), (1, 3, 3, 1), required_db=10, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["numerator"] == [2.0]
        assert math.isfinite(float(result.value))  # type: ignore[arg-type]


class TestValidationHelpers:
    """The shared input helpers, exercised where the public checks cannot reach.

    These branches are real code paths, not decoration: a broken ``__repr__``,
    an integer too large for a float, a nested ndarray, and a margin python-control
    only manages to compute under a warning.
    """

    def test_safe_repr_survives_a_broken_repr(self) -> None:
        from c5t.verification.packs.control._inputs import safe_repr

        class Hostile:
            def __repr__(self) -> str:
                raise RuntimeError("no repr for you")

        assert safe_repr(Hostile()) == "<unrepresentable Hostile>"

    def test_integer_too_large_for_a_float_is_indeterminate(self) -> None:
        from fractions import Fraction

        result = check_gain_margin(
            [Fraction(10**400)],
            [1, 1],
            required_db=0,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "not representable as a finite float"

    def test_two_dimensional_ndarray_as_a_row_is_rejected(self) -> None:
        import numpy as np

        from c5t.verification.packs.control._inputs import as_matrix

        matrix, error = as_matrix([np.array([[1.0, 2.0]]), np.array([[3.0, 4.0]])], "a")
        assert matrix is None
        assert error is not None
        assert error["error"] == "row is not one-dimensional"

    def test_two_dimensional_ndarray_is_accepted_as_a_matrix(self) -> None:
        import numpy as np

        from c5t.verification.packs.control._inputs import as_matrix

        matrix, error = as_matrix(np.array([[1.0, 2.0], [3.0, 4.0]]), "a")
        assert error is None
        assert matrix is not None
        assert matrix.shape == (2, 2)

    def test_one_dimensional_ndarray_is_not_a_matrix(self) -> None:
        import numpy as np

        from c5t.verification.packs.control._inputs import as_matrix

        matrix, error = as_matrix(np.array([1.0, 2.0]), "a")
        assert matrix is None
        assert error is not None
        assert error["error"] == "matrix is not two-dimensional"

    def test_ndarray_row_inside_a_list_is_one_dimensional(self) -> None:
        import numpy as np

        from c5t.verification.packs.control._inputs import as_matrix

        matrix, error = as_matrix([np.array([1.0, 2.0]), np.array([3.0, 4.0])], "a")
        assert error is None
        assert matrix is not None
        assert matrix.tolist() == [[1.0, 2.0], [3.0, 4.0]]

    def test_warning_from_python_control_is_indeterminate(self) -> None:
        # 1e300 / 1e300 passes validation (finite) and then subtracts to inf in
        # the response: python-control warns and the margin is not a number.
        result = check_gain_margin(
            [1e300], [1e300], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        margin_errors = result.evidence["margin_errors"]
        assert isinstance(margin_errors, dict)
        warnings_seen = margin_errors["warnings"]
        assert isinstance(warnings_seen, list)
        assert warnings_seen[0]["category"] == "RuntimeWarning"
        json.dumps(result.to_dict(), allow_nan=False)

    def test_plain_keeps_finite_and_infinite_and_drops_nan(self) -> None:
        from c5t.verification.packs.control.margins import _plain

        assert _plain(None) is None
        assert _plain(float("nan")) is None
        assert _plain(float("inf")) == float("inf")
        assert _plain(complex(2.0, 0.0)) == 2.0

    def test_plain_rejects_a_complex_margin_with_a_real_imaginary_part(self) -> None:
        from c5t.verification.packs.control.margins import _plain

        assert _plain(complex(1.0, 2.0)) is None
        assert _plain("not a number") is None

    def test_json_scalar_spells_both_infinities(self) -> None:
        from c5t.verification.packs.control.margins import _json_scalar

        assert _json_scalar(float("inf")) == "inf"
        assert _json_scalar(float("-inf")) == "-inf"
        assert _json_scalar(1.5) == 1.5
        assert _json_scalar(None) is None

    def test_degree_of_the_zero_polynomial_is_zero(self) -> None:
        from c5t.verification.packs.control.margins import _degree

        assert _degree([0.0, 0.0]) == 0
        assert _degree([0.0, 3.0, 0.0]) == 1


class TestClosedLoopStabilityGate:
    """A classical margin is only meaningful on a stable closed loop."""

    def test_good_gain_margin_on_an_unstable_loop_fails(self) -> None:
        # 0.5/(s - 1): python-control reports GM = 2 (6.02 dB), but the closed
        # loop s - 0.5 has a pole at +0.5.
        result = check_gain_margin(
            [0.5], [1, -1], required_db=3, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.FAIL
        assert result.value is None
        assert result.reason is not None
        assert "closed loop is unstable" in result.reason
        assert result.evidence is not None
        assert result.evidence["closed_loop_stable"] is False
        assert result.evidence["unstable_poles"] == [[pytest.approx(0.5), 0.0]]
        assert "margins" not in result.evidence
        json.dumps(result.to_dict(), allow_nan=False)

    def test_infinite_phase_margin_on_an_unstable_loop_fails(self) -> None:
        # Same loop: |L| < 1 everywhere would read as "small gain", but the
        # open loop is unstable and so is the closed loop.
        result = check_phase_margin([0.5], [1, -1], required_deg=30, stability_tol=STABILITY_TOL)
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "right half-plane" in result.reason

    def test_infinite_gain_margin_on_an_unstable_loop_fails(self) -> None:
        # 2/(s - 1)^2: GM is infinite, closed-loop poles 1 +/- j sqrt(2).
        result = check_gain_margin(
            [2], [1, -2, 1], required_db=6, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.FAIL
        assert result.evidence is not None
        poles = result.evidence["closed_loop_poles"]
        assert isinstance(poles, list)
        assert [pole[0] for pole in poles] == pytest.approx([1.0, 1.0])

    def test_discrete_good_gain_margin_on_an_unstable_loop_fails(self) -> None:
        # 0.5/(z - 2), dt = 1: GM = 2 (6.02 dB), closed-loop pole z = 1.5.
        result = check_gain_margin(
            [0.5], [1, -2], required_db=3, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL, dt=1
        )
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "outside the unit circle" in result.reason
        assert result.evidence is not None
        assert result.evidence["domain"] == "discrete"
        assert result.evidence["unstable_poles"] == [[pytest.approx(1.5), 0.0]]

    def test_discrete_unstable_loop_fails_the_phase_check_too(self) -> None:
        result = check_phase_margin(
            [0.5], [1, -2], required_deg=30, stability_tol=STABILITY_TOL, dt=1
        )
        assert result.status is Status.FAIL

    def test_discrete_respects_dt_where_continuous_would_pass(self) -> None:
        # 0.5/(z + 0.5) at dt = 1: closed-loop pole z = -1 on the unit circle.
        # The same coefficients in s would give a stable pole at s = -1.
        discrete = check_gain_margin(
            [0.5], [1, 0.5], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL, dt=1
        )
        assert discrete.status is Status.INDETERMINATE
        assert discrete.reason is not None
        assert "unit circle" in discrete.reason
        continuous = check_gain_margin(
            [0.5], [1, 0.5], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert continuous.status is Status.PASS

    def test_stable_loop_reports_its_poles_and_criterion(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.evidence is not None
        assert result.evidence["closed_loop_stable"] is True
        assert result.evidence["domain"] == "continuous"
        assert result.evidence["stability_tolerance"] == {"abs": 1e-9}
        assert "Re(p) < 0" in str(result.evidence["stability_criterion"])
        poles = result.evidence["closed_loop_poles"]
        assert isinstance(poles, list)
        assert len(poles) == 3
        assert all(pole[0] < 0 for pole in poles)

    def test_marginal_closed_loop_is_indeterminate(self) -> None:
        # 1/s^2: closed loop s^2 + 1, poles on the imaginary axis.
        result = check_phase_margin([1], [1, 0, 0], required_deg=0, stability_tol=STABILITY_TOL)
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "imaginary axis" in result.reason
        assert result.evidence is not None
        assert result.evidence["closed_loop_stable"] is None

    def test_algebraic_loop_is_indeterminate(self) -> None:
        # L = -1: 1 + L = 0, feedback(L, 1) has a zero denominator.
        result = check_gain_margin(
            [-1], [1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL
        )
        assert result.status is Status.INDETERMINATE
        assert result.reason == "python-control could not compute the closed loop"
        assert result.evidence is not None
        assert isinstance(result.evidence["closed_loop_errors"], dict)

    def test_gain_margin_ratio_is_reported_with_the_db_value(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.evidence is not None
        assert result.evidence["gain_margin_ratio"] == pytest.approx(4.0)
        assert result.evidence["gain_margin_db"] == pytest.approx(THIRD_ORDER_GAIN_DB)


class TestSampleTime:
    @pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), None, True, "0.1"])
    def test_invalid_dt_is_indeterminate(self, bad: object) -> None:
        for result in (
            check_gain_margin(
                [2],
                [1, 3, 3, 1],
                required_db=0,
                stability_tol=STABILITY_TOL,
                imag_tol=IMAG_TOL,
                dt=bad,
            ),
            check_phase_margin(
                [2], [1, 3, 3, 1], required_deg=0, stability_tol=STABILITY_TOL, dt=bad
            ),
        ):
            assert result.status is Status.INDETERMINATE
            assert result.reason is not None
            assert result.reason.startswith("invalid dt")
            assert result.evidence is not None
            assert result.evidence["dt_repr"] == repr(bad)
            json.dumps(result.to_dict(), allow_nan=False)

    def test_discrete_stable_loop_reports_a_finite_margin(self) -> None:
        # 0.1/((z - 1)(z - 0.5)), dt = 0.1: closed-loop poles 0.75 +/- 0.19j,
        # GM = 5 (13.98 dB), PM 62.71 deg (python-control 0.10.2).
        result = check_gain_margin(
            [0.1],
            [1, -1.5, 0.5],
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
            dt=0.1,
        )
        assert result.status is Status.PASS
        assert result.value == pytest.approx(20 * math.log10(5.0), abs=1e-6)
        phase = check_phase_margin(
            [0.1], [1, -1.5, 0.5], required_deg=60, stability_tol=STABILITY_TOL, dt=0.1
        )
        assert phase.status is Status.PASS
        assert phase.value == pytest.approx(62.714672138429705, abs=1e-6)
        assert result.evidence is not None
        assert result.evidence["dt"] == 0.1


class TestDiscreteEndpointCrossover:
    """B1: z = -1 is a real phase crossover that python-control 0.10.2 misses."""

    def test_crossover_at_z_minus_one_fails_a_3_db_requirement(self) -> None:
        # 0.45/(z + 0.5): python-control reports GM = inf, but L(-1) = -0.9, so
        # GM = 1/0.9 = 1.111 (0.915 dB). Closed-loop pole z = -0.95: stable.
        result = check_gain_margin(
            [0.45], [1, 0.5], required_db=3, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL, dt=1
        )
        assert result.status is Status.FAIL
        assert result.value == pytest.approx(20 * math.log10(1 / 0.9), abs=1e-12)
        assert result.evidence is not None
        assert result.evidence["margins"]["gain_linear"] == "inf"
        assert result.evidence["gain_margin_ratio"] == pytest.approx(1 / 0.9)
        crossings = result.evidence["endpoint_phase_crossovers"]
        assert crossings == [
            {
                "z": -1.0,
                "frequency": pytest.approx(math.pi),
                "loop_gain": pytest.approx(-0.9),
                "gain_linear": pytest.approx(1 / 0.9),
            }
        ]
        json.dumps(result.to_dict(), allow_nan=False)

    def test_crossover_at_z_minus_one_respects_dt(self) -> None:
        result = check_gain_margin(
            [0.45], [1, 0.5], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL, dt=0.1
        )
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["endpoint_phase_crossovers"][0]["frequency"] == pytest.approx(
            math.pi / 0.1
        )

    def test_crossover_at_z_one_is_found(self) -> None:
        # -0.5/(z + 0.2): L(1) = -0.4167 (GM 2.4), L(-1) = 0.625 is positive.
        # Closed-loop pole z = 0.3.
        result = check_gain_margin(
            [-0.5], [1, 0.2], required_db=0, stability_tol=STABILITY_TOL, imag_tol=IMAG_TOL, dt=1
        )
        assert result.status is Status.PASS
        assert result.value == pytest.approx(20 * math.log10(2.4), abs=1e-9)
        assert result.evidence is not None
        assert [c["z"] for c in result.evidence["endpoint_phase_crossovers"]] == [1.0]

    def test_pole_of_l_at_z_one_is_skipped(self) -> None:
        # 0.1/((z - 1)(z - 0.5)): L has a pole at z = 1; L(-1) = 0.1/3 > 0.
        result = check_gain_margin(
            [0.1],
            [1, -1.5, 0.5],
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
            dt=0.1,
        )
        assert result.evidence is not None
        assert result.evidence["endpoint_phase_crossovers"] == []

    def test_continuous_loop_has_no_endpoint_search(self) -> None:
        result = check_gain_margin(
            THIRD_ORDER_NUM,
            THIRD_ORDER_DEN,
            required_db=10,
            stability_tol=STABILITY_TOL,
            imag_tol=IMAG_TOL,
        )
        assert result.evidence is not None
        assert "endpoint_phase_crossovers" not in result.evidence


class TestLightlyDampedResonance:
    """B2: no grid decides an infinite phase margin."""

    # k wn^2/(s^2 + 2 zeta wn s + wn^2), zeta = 0.01, k = 0.03: peak |L| = 1.5
    # at wn = 10^0.02, midway between the old 25-per-decade grid points, where
    # the grid read max |L| = 0.333 and would have passed it as small gain.
    WN = 10**0.02
    NUM = (0.03 * WN**2,)
    DEN = (1, 2 * 0.01 * WN, WN**2)

    def test_resonance_crossover_is_found_and_never_infinite(self) -> None:
        result = check_phase_margin(
            self.NUM, self.DEN, required_deg=30, stability_tol=STABILITY_TOL
        )
        assert result.status is Status.PASS
        assert result.value == pytest.approx(42.37758008770254, abs=1e-6)
        assert result.evidence is not None
        assert result.evidence["infinite_phase_margin"] is False
        assert "probe_loop_gain" not in result.evidence

    def test_resonance_phase_margin_below_requirement_fails(self) -> None:
        result = check_phase_margin(
            self.NUM, self.DEN, required_deg=45, stability_tol=STABILITY_TOL
        )
        assert result.status is Status.FAIL


class TestDeclaredTolerances:
    """B3: the stability and imaginary tolerances have no defaults."""

    def test_stability_tol_is_required(self) -> None:
        with pytest.raises(TypeError):
            check_phase_margin([2], [1, 3, 3, 1], required_deg=60)  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            check_gain_margin([2], [1, 3, 3, 1], required_db=10, imag_tol=IMAG_TOL)  # type: ignore[call-arg]

    def test_imag_tol_is_required(self) -> None:
        with pytest.raises(TypeError):
            check_gain_margin([2], [1, 3, 3, 1], required_db=10, stability_tol=STABILITY_TOL)  # type: ignore[call-arg]

    def test_declared_stability_tol_is_in_evidence_and_used(self) -> None:
        # 0.5/(z + 0.5): closed-loop pole at z = -1 exactly. A wide tolerance
        # moves a nearby stable pole onto the boundary too.
        near = check_gain_margin(
            [0.49], [1, 0.5], required_db=0, stability_tol=0.05, imag_tol=IMAG_TOL, dt=1
        )
        assert near.status is Status.INDETERMINATE
        assert near.evidence is not None
        assert near.evidence["stability_tolerance"] == {"abs": 0.05}
        tight = check_gain_margin(
            [0.49], [1, 0.5], required_db=0, stability_tol=1e-6, imag_tol=IMAG_TOL, dt=1
        )
        assert tight.evidence is not None
        assert tight.evidence["closed_loop_stable"] is True

    @pytest.mark.parametrize("bad", [-1e-9, float("nan"), float("inf"), None, True])
    def test_invalid_stability_tol_is_indeterminate(self, bad: object) -> None:
        for result in (
            check_gain_margin(
                [2], [1, 3, 3, 1], required_db=0, stability_tol=bad, imag_tol=IMAG_TOL
            ),
            check_phase_margin([2], [1, 3, 3, 1], required_deg=0, stability_tol=bad),
        ):
            assert result.status is Status.INDETERMINATE
            assert result.reason is not None
            assert result.reason.startswith("invalid stability_tol")
            assert result.evidence is not None
            assert result.evidence["stability_tol_repr"] == repr(bad)

    @pytest.mark.parametrize("bad", [-1.0, float("nan"), None, "0"])
    def test_invalid_imag_tol_is_indeterminate(self, bad: object) -> None:
        result = check_gain_margin(
            [2], [1, 3, 3, 1], required_db=0, stability_tol=STABILITY_TOL, imag_tol=bad
        )
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert result.reason.startswith("invalid imag_tol")
        assert result.evidence is not None
        assert result.evidence["imag_tol_repr"] == repr(bad)


class TestNumericalEdges:
    def test_probe_skips_a_pole_of_l(self) -> None:
        from c5t.verification.packs.control.margins import _probe_gain

        # 1/s: s = 0 is a pole, so the probe moves to s = j.
        point, gain = _probe_gain([1], [1, 0], 0.0)
        assert point == [0.0, 1.0]
        assert gain == pytest.approx(1.0)

    def test_discrete_probe_skips_a_pole_at_z_one(self) -> None:
        from c5t.verification.packs.control.margins import _probe_gain

        point, gain = _probe_gain([1], [1, -1], 1.0)
        assert point == [pytest.approx(math.cos(1.0)), pytest.approx(math.sin(1.0))]
        assert gain == pytest.approx(1 / abs(complex(math.cos(1.0), math.sin(1.0)) - 1))

    def test_json_scalar_drops_nan(self) -> None:
        from c5t.verification.packs.control.margins import _json_scalar

        assert _json_scalar(float("nan")) is None
