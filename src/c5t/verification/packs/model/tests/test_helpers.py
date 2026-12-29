"""Tests for model helpers: resampling, comparing with tolerances, parameter hashes."""

from __future__ import annotations

import math

import numpy as np
import pytest

from c5t.verification.packs.model.compare import Tolerance, compare_series
from c5t.verification.packs.model.hashing import canonical_json, params_hash
from c5t.verification.packs.model.params import merge_params
from c5t.verification.packs.model.reference import REFERENCES
from c5t.verification.packs.model.resample import resample
from c5t.verification.packs.model.solver import SolverSettings


def test_resample_keeps_value_after_event() -> None:
    t = np.array([0.0, 1.0, 1.0, 2.0])
    v = np.array([0.0, 1.0, 5.0, 5.0])
    out = resample(t, v, np.array([0.0, 1.0, 1.5, 2.0]))
    assert out.tolist() == [0.0, 5.0, 5.0, 5.0]


def test_resample_rejects_mismatched_shapes() -> None:
    with pytest.raises(ValueError):
        resample(np.zeros(3), np.zeros(4), np.zeros(2))


def test_compare_uses_abs_plus_rel() -> None:
    t = np.linspace(0, 1, 3)
    cmp = compare_series(
        t,
        np.array([0.0, 1.0, 2.09]),
        np.array([0.0, 1.0, 2.0]),
        Tolerance(abs_tol=0.0, rel_tol=0.05),
    )
    assert (
        cmp.within
        and math.isclose(cmp.allowed, 0.1)
        and cmp.at_time == 1.0
        and math.isclose(cmp.max_abs_error, 0.09)
    )


def test_compare_non_finite_is_not_within() -> None:
    t = np.linspace(0, 1, 2)
    cmp = compare_series(t, np.array([0.0, np.nan]), np.zeros(2), Tolerance(abs_tol=1.0))
    assert not cmp.within
    assert cmp.to_dict()["max_abs_error"] is None


def test_tolerance_needs_a_value() -> None:
    with pytest.raises(ValueError):
        Tolerance()


def test_params_hash_is_order_independent() -> None:
    assert params_hash({"a": 1, "b": 2.0}) == params_hash({"b": 2, "a": 1.0})
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_merge_params_rejects_unknown() -> None:
    assert merge_params({"a": 1.0}, {"a": 2}) == {"a": 2.0}
    with pytest.raises(ValueError):
        merge_params({"a": 1.0}, {"b": 2})


def test_tightened_settings() -> None:
    s = SolverSettings(t_end=1.0, rtol=1e-6, atol=1e-8, max_step=0.1).tightened()
    assert (s.rtol, s.atol, s.max_step) == (1e-7, 1e-9, 0.05)
    assert SolverSettings(t_end=1.0).tightened().max_step == 0.0


@pytest.mark.parametrize(
    "bad", [{"t_end": 0}, {"t_end": 1, "n_points": 1}, {"t_end": 1, "rtol": 0}]
)
def test_settings_validation(bad: dict) -> None:
    with pytest.raises(ValueError):
        SolverSettings.from_dict(bad)


def test_msd_reference_rejects_overdamped() -> None:
    with pytest.raises(ValueError, match="zeta"):
        REFERENCES["msd_free_underdamped"].fn(np.zeros(1), {"m": 1, "k": 1, "d": 3, "x0": 1})


def test_rc_reference_fixture_numbers() -> None:
    """FX-RC: v(tau)/V = 0.632 and a = exp(-dt/tau) = 0.99005 for dt 10 ms."""
    p = {"R": 10e3, "C": 100e-6, "V": 1.0}
    v = REFERENCES["rc_step_charge"].fn(np.array([1.0, 0.01]), p)["v_c"]
    assert round(float(v[0]), 3) == 0.632
    assert round(1 - float(v[1]), 5) == 0.99005
