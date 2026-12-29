"""Convergence-order tests on synthetic errors. Nothing is stubbed or patched."""

from __future__ import annotations

import json

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import CONVERGENCE_CHECK_ID, check_convergence

STEPS = (0.1, 0.05, 0.025)
DOMAIN = (0.01, 0.2)


def _run(**over):
    args = dict(
        steps=STEPS,
        errors=[0.1**2, 0.05**2, 0.025**2],
        expected_order=2,
        validity_domain=DOMAIN,
        regime="smooth",
        rtol=1e-6,
        atol=1e-9,
    )
    return check_convergence(**(args | over))


@pytest.mark.parametrize("order", [1, 2])
def test_synthetic_order_passes(order):
    r = _run(errors=[3 * h**order for h in STEPS], expected_order=order)
    assert r.check == CONVERGENCE_CHECK_ID == "numerics.convergence"
    assert r.status is Status.PASS
    assert r.evidence["observed_order"] == pytest.approx(order)
    assert r.evidence["errors"] == [3 * h**order for h in STEPS]
    assert r.evidence["validity_domain"] == [0.01, 0.2]


def test_wrong_order_fails():
    assert _run(expected_order=1).status is Status.FAIL


def test_non_decreasing_error_fails():
    assert _run(errors=[0.01, 0.02, 0.005]).status is Status.FAIL


def test_outside_domain_indeterminate():
    assert _run(validity_domain=(0.01, 0.06)).status is Status.INDETERMINATE


@pytest.mark.parametrize(
    "over",
    [
        {"steps": (0.1, 0.05)},
        {"errors": [1.0, 0.5]},
        {"steps": (0.1, 0.06, 0.025)},
        {"errors": [1.0, 0.5, 0.0]},
        {"errors": [1.0, True, 0.1]},
        {"errors": [1.0, float("nan"), 0.1]},
        {"errors": "abc"},
        {"expected_order": True},
        {"expected_order": None},
        {"rtol": -1.0},
        {"atol": float("inf")},
        {"validity_domain": None},
        {"steps": None},
    ],
)
def test_malformed_indeterminate(over):
    assert _run(**over).status is Status.INDETERMINATE


def test_deterministic_json():
    a, b = _run(), _run()
    dump = lambda r: json.dumps(r.evidence, sort_keys=True, allow_nan=False)  # noqa: E731
    assert dump(a) == dump(b)


def _ns(**over):
    args = dict(steps=STEPS, errors=[0.3, 0.2, 0.15], validity_domain=DOMAIN, regime="non_smooth")
    return check_convergence(**(args | over))


def test_non_smooth_decrease_passes_without_order():
    r = _ns()  # order ~0.5 would FAIL the smooth path
    assert r.status is Status.PASS
    assert r.evidence["regime"] == "non_smooth"
    assert "observed_order" not in r.evidence
    assert _run(errors=[0.3, 0.2, 0.15], expected_order=2).status is Status.FAIL


def test_non_smooth_still_fails_and_gates():
    assert _ns(errors=[0.3, 0.2, 0.25]).status is Status.FAIL
    assert _ns(errors=[0.3, 0.2, 0.0]).status is Status.PASS
    assert _ns(validity_domain=(0.01, 0.06)).status is Status.INDETERMINATE
    assert _ns(errors=[0.3, 0.2, -0.1]).status is Status.INDETERMINATE


@pytest.mark.parametrize("over", [{"expected_order": 2}, {"rtol": 1e-6}, {"atol": 1e-9}])
def test_non_smooth_rejects_order_args(over):
    assert _ns(**over).status is Status.INDETERMINATE


@pytest.mark.parametrize("regime", [None, "", "Smooth", True])
def test_bad_regime_indeterminate(regime):
    assert _run(regime=regime).status is Status.INDETERMINATE


def test_smooth_requires_order_args():
    assert _run(expected_order=None).status is Status.INDETERMINATE
    assert _run(rtol=None).status is Status.INDETERMINATE
