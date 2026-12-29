"""Conservation-check tests: plain arithmetic, same unit, no conversion.

Nothing here is stubbed or patched.
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from c5t.verification.packs.common import OracleResult, Status
from c5t.verification.packs.phys import (
    ENERGY_CHECK_ID,
    POWER_CHECK_ID,
    check_energy_balance,
    check_power_balance,
)
from c5t.verification.packs.phys.energy import CHECK_ID

NAN = float("nan")
INF = float("inf")


def _energy(initial, final, energy_in, energy_out, *, rtol=1e-9, atol=1e-12):
    return check_energy_balance(
        initial=initial,
        final=final,
        energy_in=energy_in,
        energy_out=energy_out,
        rtol=rtol,
        atol=atol,
    )


def _power(power_in, power_out, d_energy_dt, *, rtol=1e-9, atol=1e-12):
    return check_power_balance(
        power_in=power_in, power_out=power_out, d_energy_dt=d_energy_dt, rtol=rtol, atol=atol
    )


def _json_safe(result: OracleResult) -> dict[str, object]:
    return json.loads(json.dumps(result.to_dict(), allow_nan=False))


class TestPass:
    def test_exact_energy_balance(self) -> None:
        result = _energy(100.0, 120.0, 30.0, 10.0)
        assert result.status is Status.PASS
        assert result.reason is None
        assert result.evidence is not None
        assert result.evidence["residual"] == 0.0

    def test_exact_power_balance(self) -> None:
        result = _power(50.0, 20.0, 30.0)
        assert result.status is Status.PASS
        assert result.reason is None

    def test_all_zero(self) -> None:
        assert _energy(0, 0, 0, 0).status is Status.PASS
        assert _power(0, 0, 0).status is Status.PASS

    def test_both_tolerances_zero_exact_balance_passes(self) -> None:
        assert _energy(1, 3, 2, 0, rtol=0, atol=0).status is Status.PASS
        assert _power(5, 2, 3, rtol=0.0, atol=0.0).status is Status.PASS

    def test_zero_energy_flows(self) -> None:
        assert _energy(42.0, 42.0, 0.0, 0.0).status is Status.PASS

    @pytest.mark.parametrize(
        ("initial", "final", "energy_in", "energy_out"),
        [(10.0, 0.0, -5.0, 5.0), (-10.0, -20.0, 0.0, 10.0), (0.0, 3.0, -2.0, -5.0)],
    )
    def test_negative_signed_flows(
        self, initial: float, final: float, energy_in: float, energy_out: float
    ) -> None:
        assert _energy(initial, final, energy_in, energy_out).status is Status.PASS

    def test_negative_power_flows(self) -> None:
        assert _power(-5.0, 5.0, -10.0).status is Status.PASS

    def test_very_large_values_use_relative_tolerance(self) -> None:
        # 1e20 has an ulp of ~16384; a residual of that size is inside rtol * scale.
        result = _energy(1e20, 1e20 + 16384, 0.0, 0.0)
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["scale"] == pytest.approx(2e20)

    def test_very_small_values_use_sum_scale_not_floor_of_one(self) -> None:
        # No unit-dependent floor: the scale is the sum of the terms.
        result = _energy(1e-30, 2e-30, 1e-30, 0.0)
        assert result.status is Status.PASS
        assert result.evidence is not None
        assert result.evidence["scale"] == pytest.approx(4e-30)

    def test_residual_inside_tolerance(self) -> None:
        assert _power(1.0, 0.0, 1.0 + 5e-10).status is Status.PASS


class TestFail:
    def test_residual_outside_tolerance(self) -> None:
        assert _power(1.0, 0.0, 1.0 + 5e-9).status is Status.FAIL

    def test_energy_fail_evidence(self) -> None:
        result = _energy(100.0, 125.0, 30.0, 10.0)
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "energy balance" in result.reason
        assert "residual" in result.reason
        ev = result.evidence
        assert ev is not None
        assert ev["residual"] == -5.0
        assert ev["scale"] == pytest.approx(265.0)
        assert ev["tolerance"] == pytest.approx(1e-12 + 1e-9 * 265.0)
        assert ev["rtol"] == 1e-9
        assert ev["atol"] == 1e-12
        assert (ev["initial"], ev["final"], ev["energy_in"], ev["energy_out"]) == (
            100.0,
            125.0,
            30.0,
            10.0,
        )
        assert result.value == -5.0
        assert result.tolerance == {"rtol": 1e-9, "atol": 1e-12}

    def test_power_fail_evidence(self) -> None:
        result = _power(50.0, 20.0, 25.0)
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "power balance" in result.reason
        ev = result.evidence
        assert ev is not None
        assert ev["residual"] == 5.0
        assert ev["scale"] == pytest.approx(95.0)
        assert {"power_in", "power_out", "d_energy_dt"} <= set(ev)

    def test_scale_is_the_largest_input_magnitude(self) -> None:
        # The same 1.0 residual passes at scale 1e10 and fails at scale 10.
        assert _power(1e10, 0.0, 1e10 - 1.0, rtol=1e-9).status is Status.PASS
        assert _power(10.0, 0.0, 9.0, rtol=1e-9).status is Status.FAIL

    def test_scale_counts_negative_inputs(self) -> None:
        result = _power(0.0, -1e10, 1e10 + 1.0)
        assert result.evidence is not None
        assert result.evidence["scale"] == pytest.approx(2e10 + 1.0)
        assert result.status is Status.PASS

    def test_zero_atol_only_relative(self) -> None:
        assert _power(1.0, 0.0, 1.0 + 1e-10, atol=0.0).status is Status.PASS
        assert _power(1.0, 0.0, 1.0 + 1e-8, atol=0.0).status is Status.FAIL

    def test_zero_rtol_only_absolute(self) -> None:
        assert _power(1e6, 0.0, 1e6 + 0.5, rtol=0.0, atol=1.0).status is Status.PASS
        assert _power(1e6, 0.0, 1e6 + 2.0, rtol=0.0, atol=1.0).status is Status.FAIL

    def test_both_tolerances_zero_any_residual_fails(self) -> None:
        assert _energy(0.1, 0.3, 0.2, 0.0, rtol=0, atol=0).status is Status.FAIL


BAD_VALUES = [True, False, "1.0", None, NAN, INF, -INF, 10**400, [1.0]]


class TestIndeterminate:
    @pytest.mark.parametrize("bad", BAD_VALUES)
    @pytest.mark.parametrize("position", range(4))
    def test_bad_energy_input(self, bad: object, position: int) -> None:
        args: list[object] = [1.0, 1.0, 0.0, 0.0]
        args[position] = bad
        result = _energy(*args)  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.reason is not None
        assert result.reason.startswith("invalid argument(s):")
        payload = _json_safe(result)
        invalid = payload["evidence"]["invalid"]  # type: ignore[index]
        assert invalid[0]["input_type"] == type(bad).__name__
        assert isinstance(invalid[0]["input_repr"], str)

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_bad_power_input(self, bad: object) -> None:
        result = _power(1.0, bad, 1.0)  # type: ignore[arg-type]
        assert result.status is Status.INDETERMINATE
        assert result.reason == "invalid argument(s): power_out"
        _json_safe(result)

    @pytest.mark.parametrize("name", ["rtol", "atol"])
    @pytest.mark.parametrize("bad", [-1e-9, -1, NAN, INF, -INF, True, "0", None])
    def test_bad_tolerance(self, name: str, bad: object) -> None:
        for result in (
            _energy(1.0, 1.0, 0.0, 0.0, **{name: bad}),  # type: ignore[arg-type]
            _power(1.0, 0.0, 1.0, **{name: bad}),  # type: ignore[arg-type]
        ):
            assert result.status is Status.INDETERMINATE
            assert result.reason == f"invalid argument(s): {name}"
            _json_safe(result)

    def test_negative_tolerance_error_is_named(self) -> None:
        result = _power(1.0, 0.0, 1.0, rtol=-1.0)
        assert result.evidence is not None
        assert result.evidence["invalid"][0]["error"] == "negative tolerance"  # type: ignore[index]

    def test_several_bad_arguments_reported_together(self) -> None:
        result = _energy(NAN, "x", 0.0, None, atol=-1)  # type: ignore[arg-type]
        assert result.reason == "invalid argument(s): initial, final, energy_out, atol"
        payload = _json_safe(result)
        assert payload["evidence"]["valid_inputs"] == {"energy_in": 0.0, "rtol": 1e-9}  # type: ignore[index]

    def test_reason_is_stable(self) -> None:
        a = _power(NAN, 0.0, 0.0)
        b = _power(INF, 0.0, 0.0)
        assert a.reason == b.reason == "invalid argument(s): power_in"

    def test_residual_overflow_is_indeterminate(self) -> None:
        result = _energy(1e308, 0.0, 1e308, 0.0)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "energy balance scale overflowed to a non-finite value"
        _json_safe(result)

    def test_tolerance_overflow_is_indeterminate(self) -> None:
        result = _power(1e308, 0.0, 1e308, rtol=1e308)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "power balance scale overflowed to a non-finite value"
        _json_safe(result)


class TestShape:
    def test_ids(self) -> None:
        assert CHECK_ID == ENERGY_CHECK_ID == "energy.balance"
        assert POWER_CHECK_ID == "energy.power_balance"
        assert _energy(0, 0, 0, 0).check == "energy.balance"
        assert _power(0, 0, 0).check == "energy.power_balance"
        assert _power(NAN, 0, 0).check == "energy.power_balance"

    @pytest.mark.parametrize(
        "call",
        [
            lambda: _energy(100.0, 120.0, 30.0, 10.0),
            lambda: _energy(100.0, 125.0, 30.0, 10.0),
            lambda: _energy(NAN, 1.0, 0.0, 0.0),
            lambda: _power(50.0, 20.0, 25.0),
            lambda: _power(1e308, 0.0, 1e308, rtol=1e308),
        ],
    )
    def test_two_runs_identical_and_serialisable(self, call) -> None:  # type: ignore[no-untyped-def]
        first, second = call(), call()
        assert first == second
        assert first.to_json() == second.to_json()
        assert dataclasses.asdict(first) == dataclasses.asdict(second)
        json.dumps(dataclasses.asdict(first), allow_nan=False)
        assert OracleResult.from_dict(first.to_dict()) == first

    def test_no_unit_inference_from_labels(self) -> None:
        # A caller thinking "1 kWh in, 1000 Wh out" gets no conversion: the numbers
        # are the numbers, so the ledger is off by 999, not balanced.
        kwh_vs_wh = _energy(initial=0.0, final=0.0, energy_in=1.0, energy_out=1000.0)
        assert kwh_vs_wh.status is Status.FAIL
        assert kwh_vs_wh.evidence is not None
        assert kwh_vs_wh.evidence["residual"] == -999.0
        assert kwh_vs_wh.evidence["energy_in"] == 1.0
        assert kwh_vs_wh.evidence["energy_out"] == 1000.0
        assert kwh_vs_wh.unit is None
        # Same numbers, "J" in mind: identical result.
        joules = _energy(0.0, 0.0, 1.0, 1000.0)
        assert joules == kwh_vs_wh
        # The stated balance holds exactly when the numbers do.
        assert _energy(0.0, -999.0, 1.0, 1000.0).status is Status.PASS


def test_energy_balance_is_keyword_only() -> None:
    with pytest.raises(TypeError):
        check_energy_balance(0.0, 0.0, 0.0, 0.0)  # type: ignore[misc]


def test_power_balance_is_keyword_only() -> None:
    with pytest.raises(TypeError):
        check_power_balance(0.0, 0.0, 0.0)  # type: ignore[misc]


def test_tolerances_have_no_defaults() -> None:
    with pytest.raises(TypeError):
        check_energy_balance(initial=0.0, final=0.0, energy_in=0.0, energy_out=0.0)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        check_power_balance(power_in=0.0, power_out=0.0, d_energy_dt=0.0)  # type: ignore[call-arg]


def test_same_system_in_j_and_pj_has_same_verdict() -> None:
    # The old max(1.0, ...) floor turned this 100x residual into a false PASS.
    joules = _energy(0.0, 0.0, 1e-12, 1e-10, rtol=1e-9, atol=1e-12)
    picojoules = _energy(0.0, 0.0, 1.0, 100.0, rtol=1e-9, atol=1e-12)
    assert joules.status is Status.FAIL
    assert picojoules.status is Status.FAIL


def test_scale_is_the_sum_of_absolute_terms() -> None:
    result = _energy(100.0, 120.0, 30.0, 10.0)
    assert result.evidence["scale"] == pytest.approx(260.0)
