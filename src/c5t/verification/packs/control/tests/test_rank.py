"""Rank tests: full rank passes, defective rank fails, bad shapes never raise."""

from __future__ import annotations

import json
from typing import ClassVar

import pytest

from c5t.verification.packs.common import OracleResult, Status
from c5t.verification.packs.control import check_rank
from c5t.verification.packs.control.rank import RANK_CHECK_ID

# Classic controllable/observable second-order model:
#   A = [[0, 1], [-1, -1]], B = [[0], [1]], C = [[0, 1]]
# Controllability matrix [B, AB] = [[0, 1], [1, -1]] has rank 2.
CLASSIC_A = [[0, 1], [-1, -1]]
CLASSIC_B = [[0], [1]]
CLASSIC_C = [[0, 1]]


RTOL = 1e-10
MIN_GAP = 1e3


def rank(a: object, b: object, **kwargs: object) -> OracleResult:
    """``check_rank`` with this module's declared tolerances."""
    return check_rank(a, b, rtol=RTOL, min_gap=MIN_GAP, **kwargs)  # type: ignore[arg-type]


class TestControllability:
    def test_classic_second_order_is_controllable(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_B, kind="controllability")
        assert result.status is Status.PASS
        assert result.reason is None
        assert result.value == 2
        assert result.unit == "1"

    def test_evidence_carries_shapes_and_the_required_rank(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_B, kind="controllability")
        assert result.evidence is not None
        assert result.evidence["kind"] == "controllability"
        assert result.evidence["a_shape"] == [2, 2]
        assert result.evidence["b_shape"] == [2, 1]
        assert result.evidence["controllability_matrix_shape"] == [2, 2]
        assert result.evidence["required_rank"] == 2
        assert result.evidence["rank"] == 2
        assert result.evidence["rank_deficit"] == 0

    def test_evidence_carries_the_singular_values_and_tolerance(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_B, kind="controllability")
        assert result.evidence is not None
        singular_values = result.evidence["singular_values"]
        assert isinstance(singular_values, list)
        assert len(singular_values) == 2
        assert singular_values == sorted(singular_values, reverse=True)
        tolerance = result.evidence["tolerance"]
        assert isinstance(tolerance, dict)
        assert tolerance["rtol"] == 1e-10
        assert result.evidence["sigma_max"] == pytest.approx(singular_values[0])
        assert result.evidence["threshold"] == pytest.approx(1e-10 * singular_values[0])

    def test_default_kind_is_controllability(self) -> None:
        assert rank(CLASSIC_A, CLASSIC_B).status is Status.PASS

    def test_defective_pair_fails_with_the_deficit(self) -> None:
        # Diagonal A with B on one axis: the reachable set is one-dimensional.
        result = rank([[1, 0], [0, 2]], [[1], [0]], kind="controllability")
        assert result.status is Status.FAIL
        assert result.value == 1
        assert result.reason is not None
        assert "rank 1" in result.reason
        assert "required 2" in result.reason
        assert "deficit 1" in result.reason

    def test_defective_evidence_reports_the_zero_singular_value(self) -> None:
        result = rank([[1, 0], [0, 2]], [[1], [0]], kind="controllability")
        assert result.evidence is not None
        singular_values = result.evidence["singular_values"]
        assert isinstance(singular_values, list)
        assert singular_values[-1] == pytest.approx(0.0, abs=1e-12)
        assert result.evidence["rank_deficit"] == 1

    def test_single_state_is_controllable_with_a_nonzero_input(self) -> None:
        assert rank([[2]], [[1]]).status is Status.PASS

    def test_single_state_with_zero_input_fails(self) -> None:
        result = rank([[2]], [[0]])
        assert result.status is Status.FAIL
        assert result.value == 0

    def test_triple_integrator_is_controllable(self) -> None:
        a = [[0, 1, 0], [0, 0, 1], [0, 0, 0]]
        b = [[0], [0], [1]]
        assert rank(a, b, kind="controllability").status is Status.PASS

    def test_multi_input_pair_can_be_full_rank(self) -> None:
        # Two independent inputs on the classic pair: B = I is full rank.
        assert rank(CLASSIC_A, [[1, 0], [0, 1]]).status is Status.PASS

    def test_input_acting_on_one_mode_only_is_defective(self) -> None:
        assert rank([[1, 0], [0, 1]], [[1, 0], [0, 0]]).status is Status.FAIL


class TestObservability:
    def test_classic_second_order_is_observable(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_C, kind="observability")
        assert result.status is Status.PASS
        assert result.value == 2

    def test_evidence_names_the_observability_matrix(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_C, kind="observability")
        assert result.evidence is not None
        assert result.evidence["kind"] == "observability"
        assert result.evidence["observability_matrix_shape"] == [2, 2]
        assert result.evidence["b_shape"] == [1, 2]

    def test_unobservable_mode_fails(self) -> None:
        # Only the first state is measured; the second never appears.
        result = rank([[1, 0], [0, 2]], [[1, 0]], kind="observability")
        assert result.status is Status.FAIL
        assert result.value == 1
        assert result.reason is not None
        assert "observability matrix has rank 1" in result.reason

    def test_single_measurement_of_a_single_state_passes(self) -> None:
        assert rank([[3]], [[1]], kind="observability").status is Status.PASS

    def test_two_measurements_of_one_state_still_pass(self) -> None:
        assert rank([[3]], [[1], [2]], kind="observability").status is Status.PASS


class TestShapes:
    def test_non_square_state_matrix_is_indeterminate(self) -> None:
        result = rank([[1, 2]], [[1], [1]], kind="controllability")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "not square" in result.reason

    def test_controllability_b_with_too_few_rows_is_indeterminate(self) -> None:
        result = rank(CLASSIC_A, [[1]], kind="controllability")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "2 rows" in result.reason

    def test_observability_b_with_too_few_columns_is_indeterminate(self) -> None:
        result = rank(CLASSIC_A, [[1], [1]], kind="observability")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "2 columns" in result.reason

    def test_rectangular_b_is_fine_for_controllability(self) -> None:
        a = [[0, 1], [-1, -1]]
        b = [[0, 1], [1, 0]]
        assert rank(a, b, kind="controllability").status is Status.PASS


class TestInvalidInput:
    def test_unknown_kind_is_indeterminate(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_B, kind="reachability")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "unsupported kind" in result.reason
        assert result.evidence is not None
        assert result.evidence["kinds"] == ["controllability", "observability"]

    @pytest.mark.parametrize("kind", [None, 1, True, ["controllability"]])
    def test_non_string_kind_is_indeterminate(self, kind: object) -> None:
        result = rank(CLASSIC_A, CLASSIC_B, kind=kind)  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence["kind_repr"] == repr(kind)

    def test_ragged_matrix_is_indeterminate(self) -> None:
        for value in ([[1, 2], [3]], [[1], [2, 3]]):
            result = rank(value, [[1], [1]])
            assert result.status is Status.INDETERMINATE
            assert result.evidence is not None
            errors = result.evidence["errors"]
            assert isinstance(errors, list)
            assert errors[0]["error"] == "ragged matrix"

    def test_empty_matrix_is_indeterminate(self) -> None:
        for value in ([], [[]]):
            result = rank(value, [[1]])
            assert result.status is Status.INDETERMINATE

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_entry_is_indeterminate(self, bad: float) -> None:
        result = rank([[bad, 0], [0, 1]], [[1], [0]])
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "non-finite number"

    def test_bool_entry_is_indeterminate(self) -> None:
        result = rank([[True, 0], [0, 1]], [[1], [0]])
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "not a real number"

    def test_string_entry_is_indeterminate(self) -> None:
        result = rank([["1", 0], [0, 1]], [[1], [0]])
        assert result.status is Status.INDETERMINATE

    def test_row_that_is_not_a_sequence_is_indeterminate(self) -> None:
        result = rank([1, 2], [[1], [1]])
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        errors = result.evidence["errors"]
        assert isinstance(errors, list)
        assert errors[0]["error"] == "row is not a sequence"

    @pytest.mark.parametrize("bad", [None, 3, "matrix", {"a": 1}, [[1.0]]])
    def test_non_matrix_input_is_indeterminate(self, bad: object) -> None:
        result = rank(bad, [[1], [1]])  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE

    def test_bad_b_is_reported_separately(self) -> None:
        result = rank(CLASSIC_A, [[1], [float("nan")]])
        assert result.status is Status.INDETERMINATE
        assert result.evidence is not None
        assert result.evidence.get("b_repr") is not None
        json.dumps(result.to_dict(), allow_nan=False)

    def test_zero_matrix_is_rank_zero_not_an_error(self) -> None:
        result = rank([[0, 0], [0, 0]], [[0], [0]])
        assert result.status is Status.FAIL
        assert result.value == 0


class TestResultShape:
    def test_check_id_is_stable(self) -> None:
        assert RANK_CHECK_ID == "control.rank"
        assert rank(CLASSIC_A, CLASSIC_B).check == "control.rank"

    @pytest.mark.parametrize(
        ("a", "b", "kind"),
        [
            (CLASSIC_A, CLASSIC_B, "controllability"),
            (CLASSIC_A, CLASSIC_C, "observability"),
            ([[1, 0], [0, 2]], [[1], [0]], "controllability"),
            ([[1, 0], [0, 2]], [[1, 0]], "observability"),
            ([[1, 2]], [[1], [1]], "controllability"),
            ([], [], "controllability"),
        ],
    )
    def test_every_status_serialises_to_json(self, a: object, b: object, kind: str) -> None:
        result = rank(a, b, kind=kind)
        json.dumps(result.to_dict(), allow_nan=False)
        payload = json.loads(result.to_json())
        assert payload["check"] == "control.rank"

    def test_two_runs_are_identical(self) -> None:
        first = rank(CLASSIC_A, CLASSIC_B, kind="controllability")
        second = rank(CLASSIC_A, CLASSIC_B, kind="controllability")
        assert first.to_dict() == second.to_dict()
        assert first.to_json() == second.to_json()

    def test_observability_two_runs_are_identical(self) -> None:
        first = rank([[1, 0], [0, 2]], [[1, 0]], kind="observability")
        second = rank([[1, 0], [0, 2]], [[1, 0]], kind="observability")
        assert first.to_dict() == second.to_dict()

    def test_integer_matrices_are_accepted(self) -> None:
        result = rank(([0, 1], [-1, -1]), ([0], [1]))
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["a_shape"] == [2, 2]


class TestNumericalOverflow:
    """A pair whose block matrix overflows is a numerical failure, not a crash.

    ``1e308`` entries are finite and pass validation; ``A @ B`` then overflows
    to ``inf``. NumPy warns during the matmul and the SVD refuses the result.
    The check must return ``INDETERMINATE`` with the failure in evidence.
    """

    OVERFLOW_A: ClassVar[list[list[float]]] = [[1e308, 0.0], [0.0, 1e308]]

    def test_controllability_overflow_is_indeterminate(self) -> None:
        result = rank(self.OVERFLOW_A, [[1e308], [1e308]], kind="controllability")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert result.evidence is not None
        json.dumps(result.to_dict(), allow_nan=False)

    def test_observability_overflow_is_indeterminate(self) -> None:
        result = rank(self.OVERFLOW_A, [[1e308, 1e308]], kind="observability")
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None

    def test_overflow_does_not_escape_as_a_warning(self) -> None:
        # pytest turns warnings into errors; this call must not emit one.
        assert (
            rank(self.OVERFLOW_A, [[1e308], [1e308]], kind="controllability").status
            is Status.INDETERMINATE
        )


class TestDeclaredTolerance:
    def test_rtol_and_min_gap_are_required_keywords(self) -> None:
        with pytest.raises(TypeError):
            check_rank(CLASSIC_A, CLASSIC_B)  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            check_rank(CLASSIC_A, CLASSIC_B, rtol=1e-10)  # type: ignore[call-arg]

    @pytest.mark.parametrize("bad", [0, 1, -1e-3, 2.0, float("nan"), None, True, "1e-10"])
    def test_invalid_rtol_is_indeterminate(self, bad: object) -> None:
        result = check_rank(CLASSIC_A, CLASSIC_B, rtol=bad, min_gap=MIN_GAP)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "invalid rtol: expected 0 < rtol < 1"
        assert result.evidence is not None
        assert result.evidence["rtol_repr"] == repr(bad)
        json.dumps(result.to_dict(), allow_nan=False)

    @pytest.mark.parametrize("bad", [1, 0.5, -10, float("inf"), None, False])
    def test_invalid_min_gap_is_indeterminate(self, bad: object) -> None:
        result = check_rank(CLASSIC_A, CLASSIC_B, rtol=RTOL, min_gap=bad)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "invalid min_gap: expected min_gap > 1"

    def test_declared_tolerances_are_in_evidence(self) -> None:
        result = check_rank(CLASSIC_A, CLASSIC_B, rtol=1e-8, min_gap=50)
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["tolerance"] == {"rtol": 1e-8, "min_gap": 50.0}


class TestSingularValueGap:
    def test_full_rank_gap_is_sigma_n_over_the_floor(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_B)
        assert result.evidence is not None
        values = result.evidence["singular_values"]
        assert isinstance(values, list)
        assert result.evidence["gap"] == pytest.approx(values[-1] / (RTOL * values[0]))

    def test_exact_deficit_has_an_infinite_gap(self) -> None:
        result = rank([[1, 0], [0, 2]], [[1], [0]])
        assert result.status is Status.FAIL
        assert result.evidence is not None
        assert result.evidence["gap"] == "inf"

    def test_zero_matrix_has_no_gap(self) -> None:
        result = rank([[0, 0], [0, 0]], [[0], [0]])
        assert result.evidence is not None
        assert result.evidence["gap"] is None

    def test_nearly_repeated_eigenvalues_are_an_ambiguous_rank(self) -> None:
        # diag(1, 1 + 1e-8) with B = [1, 1]: controllable in exact arithmetic,
        # but sigma_2 sits only ~10x above the 1e-10 floor.
        result = rank([[1, 0], [0, 1 + 1e-8]], [[1], [1]])
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "ambiguous rank" in result.reason
        assert result.evidence is not None
        gap = result.evidence["gap"]
        assert isinstance(gap, float)
        assert gap < MIN_GAP
        json.dumps(result.to_dict(), allow_nan=False)

    def test_the_same_pair_passes_with_a_looser_declared_gap(self) -> None:
        result = check_rank([[1, 0], [0, 1 + 1e-8]], [[1], [1]], rtol=1e-10, min_gap=2)
        assert result.status is Status.PASS


class TestBadlyScaled:
    """A = diag(1e-6, 1e-3, 1, 1e3, 1e6), B = ones: controllable (distinct
    eigenvalues, every mode excited), but A^4 B spans 24 decades and the
    Krylov SVD reports rank 1 with a huge gap -- a confident wrong FAIL.
    PBH sees full rank; the disagreement must be INDETERMINATE."""

    A: ClassVar[list[list[float]]] = [
        [1e-6, 0, 0, 0, 0],
        [0, 1e-3, 0, 0, 0],
        [0, 0, 1.0, 0, 0],
        [0, 0, 0, 1e3, 0],
        [0, 0, 0, 0, 1e6],
    ]

    def test_badly_scaled_controllable_pair_is_not_a_fail(self) -> None:
        result = rank(self.A, [[1]] * 5)
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert "disagree" in result.reason

    def test_evidence_shows_both_oracles(self) -> None:
        result = rank(self.A, [[1]] * 5)
        assert result.evidence is not None
        assert result.evidence["rank"] == 1
        assert result.evidence["pbh_full_rank"] is True
        pbh = result.evidence["pbh"]
        assert isinstance(pbh, list)
        assert len(pbh) == 5
        assert all(test["rank"] == 5 for test in pbh)
        json.dumps(result.to_dict(), allow_nan=False)

    def test_badly_scaled_observability_is_not_a_fail_either(self) -> None:
        assert rank(self.A, [[1] * 5], kind="observability").status is Status.INDETERMINATE


class TestPbh:
    def test_pbh_agrees_on_the_classic_pair(self) -> None:
        result = rank(CLASSIC_A, CLASSIC_B)
        assert result.evidence is not None
        assert result.evidence["pbh_full_rank"] is True
        pbh = result.evidence["pbh"]
        assert isinstance(pbh, list)
        # Complex-conjugate eigenvalues of the classic A, as [re, im].
        assert sorted(test["eigenvalue"][1] for test in pbh) == pytest.approx(
            [-(3**0.5) / 2, 3**0.5 / 2]
        )

    def test_pbh_names_the_uncontrollable_eigenvalue(self) -> None:
        result = rank([[1, 0], [0, 2]], [[1], [0]])
        assert result.evidence is not None
        pbh = result.evidence["pbh"]
        assert isinstance(pbh, list)
        deficient = [test["eigenvalue"] for test in pbh if test["rank"] < 2]
        assert deficient == [[2.0, 0.0]]
