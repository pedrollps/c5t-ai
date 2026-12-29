"""Tier 2 checks: real inputs, no patching; the environment is passed explicitly."""

from __future__ import annotations

import json
import math

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import check_bitwise, check_lipschitz, check_well_posed

NAN = float("nan")
INF = float("inf")
ENV = {"OMP_NUM_THREADS": "1", "PYTHONHASHSEED": "0"}


def _wp(**kw):
    base = dict(inputs={"x": 1.0}, domain={"x": (0.0, 2.0)}, conditions={"stable": True})
    return check_well_posed(**{**base, **kw})


def _bw(first, second, **kw):
    return check_bitwise(
        **{"first": first, "second": second, "declared_environment": ENV, "environ": dict(ENV)} | kw
    )


def test_well_posed_pass_fail_indeterminate():
    assert _wp().status is Status.PASS
    r = _wp(conditions={"stable": True, "bounded": False})
    assert (r.status, r.evidence["violated"]) == (Status.FAIL, ["bounded"])
    r = _wp(inputs={"x": 2.5})
    assert (r.status, r.evidence["outside"]) == (Status.INDETERMINATE, ["x"])
    assert _wp(inputs={"x": 2.0}).status is Status.PASS  # closed interval


@pytest.mark.parametrize(
    "kw",
    [
        {"inputs": {"x": True}},
        {"inputs": {"x": NAN}},
        {"inputs": {"x": INF}},
        {"inputs": {"y": 1.0}},
        {"inputs": {}},
        {"domain": {"x": (2.0, 0.0)}},
        {"domain": {"x": (0.0, NAN)}},
        {"domain": {"x": (0.0,)}},
        {"conditions": {}},
        {"conditions": {"stable": 1}},
        {"conditions": None},
        {"inputs": None},
    ],
)
def test_well_posed_bad_input(kw):
    r = _wp(**kw)
    assert r.status is Status.INDETERMINATE and r.reason
    json.loads(r.to_json())


def test_well_posed_requires_all_arguments():
    with pytest.raises(TypeError):
        check_well_posed(inputs={"x": 1.0}, domain={"x": (0.0, 2.0)})  # type: ignore[call-arg]


def test_lipschitz_pass_fail_boundary():
    xs, ys = [0.0, 1.0, 2.0], [0.0, 2.0, 3.0]  # max slope 2
    r = check_lipschitz(xs=xs, ys=ys, declared_bound=2.0)
    assert (r.status, r.value, r.evidence["estimate_is_lower_bound"]) == (Status.PASS, 2.0, True)
    r = check_lipschitz(xs=xs, ys=ys, declared_bound=math.nextafter(2.0, 0.0))
    assert r.status is Status.FAIL and r.value == 2.0 and r.evidence["argmax_pair"] == [0, 1]
    # all pairs, not just neighbours: slope(0,2) = 1.5 is not the max but is compared
    assert check_lipschitz(xs=xs, ys=ys, declared_bound=2.0).evidence["pairs_compared"] == 3


def test_lipschitz_not_a_function_and_degenerate():
    r = check_lipschitz(xs=[1.0, 1.0], ys=[0.0, 1.0], declared_bound=1e9)
    assert r.status is Status.FAIL
    assert check_lipschitz(xs=[1.0, 1.0], ys=[3.0, 3.0], declared_bound=1.0).status is (
        Status.INDETERMINATE
    )


@pytest.mark.parametrize(
    "kw",
    [
        {"xs": [0.0]},
        {"xs": [0.0, True]},
        {"xs": [0.0, NAN]},
        {"ys": [0.0, INF]},
        {"ys": [0.0, 1.0, 2.0]},
        {"xs": "ab"},
        {"declared_bound": True},
        {"declared_bound": NAN},
        {"declared_bound": -1.0},
        {"declared_bound": None},
        {"xs": [0.0, 1e-308], "ys": [0.0, 1e308]},  # slope overflows
    ],
)
def test_lipschitz_bad_input(kw):
    r = check_lipschitz(**{"xs": [0.0, 1.0], "ys": [0.0, 1.0], "declared_bound": 1.0} | kw)
    assert r.status is Status.INDETERMINATE and r.reason
    json.loads(r.to_json())


def test_lipschitz_sample_cap_is_explicit():
    n = 2001
    r = check_lipschitz(xs=list(range(n)), ys=[0.0] * n, declared_bound=1.0)
    assert r.status is Status.INDETERMINATE and "2000" in r.reason


def test_bitwise_pass_and_mismatch():
    r = _bw([1.0, 0.1 + 0.2], [1.0, 0.1 + 0.2])
    assert (r.status, r.value) == (Status.PASS, 0)
    r = _bw([1.0, 0.3], [1.0, 0.1 + 0.2])  # 1 ulp apart
    assert (r.status, r.value, r.evidence["first_mismatch"]) == (Status.FAIL, 1, 1)
    assert _bw([0.0], [-0.0]).status is Status.FAIL  # sign bit counts
    assert _bw([1.0], [1.0, 1.0]).status is Status.FAIL


def test_bitwise_environment():
    r = _bw([1.0], [1.0], environ={"OMP_NUM_THREADS": "4", "PYTHONHASHSEED": "0"})
    assert r.status is Status.INDETERMINATE and "OMP_NUM_THREADS" in r.reason
    r = _bw([1.0], [1.0], environ={"PYTHONHASHSEED": "0"})  # unset is not "1"
    assert (
        r.status is Status.INDETERMINATE
        and r.evidence["actual_environment"]["OMP_NUM_THREADS"] is None
    )
    # environ=None reads the real process environment, which does not hold this value
    r = check_bitwise(first=[1.0], second=[1.0], declared_environment={"C5T_NOPE": "1"})
    assert r.status is Status.INDETERMINATE


@pytest.mark.parametrize(
    "kw",
    [
        {"first": []},
        {"first": [True], "second": [True]},
        {"first": [NAN], "second": [NAN]},
        {"first": [1], "second": "x"},
        {"declared_environment": {}},
        {"declared_environment": {"A": 1}},
        {"declared_environment": None},
        {"environ": 3},
    ],
)
def test_bitwise_bad_input(kw):
    r = _bw(**({"first": [1.0], "second": [1.0]} | kw))
    assert r.status is Status.INDETERMINATE and r.reason
    json.loads(r.to_json())


def test_deterministic_json_all_checks():
    calls = [
        lambda: _wp(),
        lambda: _wp(conditions={"c": False}),
        lambda: check_lipschitz(xs=[0.0, 1.0], ys=[0.0, 3.0], declared_bound=1.0),
        lambda: _bw([1.0, 2.0], [1.0, 2.5]),
    ]
    for call in calls:
        assert call().to_json() == call().to_json()
