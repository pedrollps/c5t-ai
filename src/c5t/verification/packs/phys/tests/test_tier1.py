"""Tier 1 checks: gaps are INDETERMINATE, mistakes are FAIL, nothing raises."""

import json
import math

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import (
    check_arithmetic,
    check_limits,
    check_origin,
    check_two_derivations,
)

SPEED = "m*g/b*(1 - exp(-b*t/m))"
SYMBOLS = {
    name: {"domain": domain, "assumptions": ["real", "nonnegative" if name == "t" else "positive"]}
    for name, domain in {"m": [0.1, 10], "g": [1, 20], "b": [0.01, 5], "t": [0, 10]}.items()
}
NUMERIC = dict(rtol=1e-9, atol=1e-12, seed=0, n_points=10, allow_numeric=True)
MAGNITUDE = {"at": {"m": 1, "g": 9.8, "b": 0.5, "t": 1}, "expected": 10, "decades": 0.5}
LIMIT = {"symbol": "b", "to": 0, "expected": "g*t"}
NUMBER = {"name": "b", "value": 0.5, "origin": "ESTIMATED", "ref": "problem statement"}


def arithmetic(**changes):
    base = dict(expression="0.1 + 0.2", values={}, observed=0.3, rtol=0, atol=0)
    return check_arithmetic(**(base | changes))


def derivations(*pairs, **changes):
    rows = [{"method": method, "expression": text} for method, text in pairs]
    base = dict(result=SPEED, derivations=rows, symbols=SYMBOLS, **NUMERIC)
    return check_two_derivations(**(base | changes))


def limits(**changes):
    base = dict(expression=SPEED, symbols=SYMBOLS, limits=[LIMIT], magnitude=MAGNITUDE, **NUMERIC)
    return check_limits(**(base | changes))


def test_arithmetic_is_exact_on_decimals_where_floats_are_not():
    assert 0.1 + 0.2 != 0.3
    assert arithmetic().status is Status.PASS
    assert arithmetic(expression="a + b", values={"a": 0.1, "b": 0.2}).status is Status.PASS
    assert arithmetic(observed=0.1 + 0.2).status is Status.FAIL


@pytest.mark.parametrize(
    "changes",
    [
        {"expression": "1/0"},
        {"expression": "a"},
        {"expression": "__import__('os')"},
        {"values": [1]},
        {"values": {"a": math.nan}},
        {"values": {"a": True}},
        {"observed": "0.3"},
        {"atol": -1},
    ],
)
def test_arithmetic_gaps(changes):
    got = arithmetic(**changes)
    assert got.status is Status.INDETERMINATE
    json.dumps(got.to_dict(), allow_nan=False)


@pytest.mark.parametrize(
    "change", [{"origin": "guess"}, {"origin": "cited"}, {"origin": None}, {"ref": " "}]
)
def test_number_without_a_usable_label_fails(change):
    assert check_origin(numbers=[NUMBER]).status is Status.PASS
    assert check_origin(numbers=[NUMBER | change]).status is Status.FAIL


@pytest.mark.parametrize(
    "numbers", [None, [], ["b"], [{"name": "b"}], [NUMBER, NUMBER], [NUMBER | {"value": math.inf}]]
)
def test_origin_gaps(numbers):
    assert check_origin(numbers=numbers).status is Status.INDETERMINATE


def test_one_derivation_or_the_same_method_twice_is_no_proof():
    assert derivations(("a", SPEED), ("b", SPEED)).status is Status.PASS
    assert derivations(("a", SPEED)).status is Status.INDETERMINATE
    assert derivations(("a", SPEED), (" A", SPEED)).status is Status.INDETERMINATE
    assert derivations(("a", SPEED), ("", SPEED)).status is Status.INDETERMINATE


def test_a_wrong_derivation_beats_an_unreadable_one():
    assert derivations(("a", SPEED), ("b", "q")).status is Status.INDETERMINATE
    assert derivations(("a", "q"), ("b", "2*g*t")).status is Status.FAIL


def test_limits_finite_infinite_and_from_the_left():
    far = {"symbol": "t", "to": "oo", "expected": "m*g/b"}
    assert limits(limits=[LIMIT, far]).status is Status.PASS
    assert limits(limits=[far | {"expected": "oo"}]).status is Status.FAIL
    assert limits(limits=[LIMIT | {"expected": "2*g*t"}]).status is Status.FAIL
    x = {"x": {"domain": [0, 1], "assumptions": ["real"]}}
    pole = dict(expression="1/(1 - x)", symbols=x, magnitude=MAGNITUDE | {"at": {"x": 0.9}})
    row = {"symbol": "x", "to": 1, "expected": "oo"}
    assert limits(**pole, limits=[row]).status is Status.PASS
    # -oo on one side of an interior pole: "tends to oo" is false there
    x = {"x": {"domain": [0, 2], "assumptions": ["real"]}}
    assert limits(**(pole | {"symbols": x}), limits=[row]).status is Status.FAIL
    sign = dict(expression="m*g/b*(1 - exp(-t/m))")  # oo times a factor SymPy cannot sign
    assert limits(**sign, limits=[LIMIT]).status is Status.FAIL
    unsettled = limits(**sign, limits=[LIMIT | {"expected": "oo"}])
    assert unsettled.status is Status.INDETERMINATE


@pytest.mark.parametrize("expected", [100, 0.1, -10])
def test_wrong_order_of_magnitude_or_sign_fails(expected):
    got = limits(magnitude=MAGNITUDE | {"expected": expected})
    assert got.status is Status.FAIL
    assert "order of magnitude" in got.reason


@pytest.mark.parametrize(
    "changes",
    [
        {"expression": "z"},
        {"limits": []},
        {"limits": [LIMIT | {"symbol": "z"}]},
        {"limits": [LIMIT | {"to": "a lot"}]},
        {"limits": [LIMIT | {"expected": 5}]},
        {"magnitude": None},
        {"magnitude": MAGNITUDE | {"expected": 0}},
        {"magnitude": MAGNITUDE | {"at": {"m": 1}}},
        {"magnitude": MAGNITUDE | {"decades": -1}},
    ],
)
def test_limits_gaps(changes):
    got = limits(**changes)
    assert got.status is Status.INDETERMINATE
    json.dumps(got.to_dict(), allow_nan=False)
