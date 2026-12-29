"""Equation-equivalence tests: real SymPy, nothing stubbed or patched."""

from __future__ import annotations

import inspect
import json
import os
import sys
from pathlib import Path

import pytest

import c5t.verification.packs.common
import c5t.verification.packs.phys
from c5t.core.process import run_tool
from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import EQUATIONS_CHECK_ID, check_equation_equivalent
from c5t.verification.packs.phys import equations as eq_module

SYMBOLS = {
    "x": {"domain": [0.5, 2.0], "assumptions": ["real", "positive"], "unit": "m"},
    "y": {"domain": [-1.0, 1.0], "assumptions": ["real"]},
}
CONTROLS = {"rtol": 1e-9, "atol": 1e-12, "seed": 7, "n_points": 5}


def _check(actual, expected, *, allow_numeric=False, symbols=None, **overrides):
    controls = {**CONTROLS, **overrides}
    return check_equation_equivalent(
        actual=actual,
        expected=expected,
        symbols=SYMBOLS if symbols is None else symbols,
        allow_numeric=allow_numeric,
        **controls,
    )


@pytest.mark.parametrize(
    ("actual", "expected", "method"),
    [
        ("(x + y)**2", "x**2 + 2*x*y + y**2", "symbolic:expand"),
        ("(x**2 - 1)/(x - 1)", "x + 1", "symbolic:cancel"),
        ("sin(x)**2 + cos(x)**2", "1", "symbolic:trigsimp"),
        ("sqrt(x**2)", "x", "symbolic:expand"),  # holds because x is positive
    ],
)
def test_symbolic_proof_passes(actual, expected, method):
    result = _check(actual, expected)
    assert result.status is Status.PASS
    assert result.check == EQUATIONS_CHECK_ID
    assert result.evidence["method"] == method
    assert result.evidence["points"] == []
    assert result.evidence["status"] == "PASS"


def test_counterexample_fails():
    result = _check("x + 1", "x")
    assert result.status is Status.FAIL
    assert result.evidence["method"] == "numeric"
    assert len(result.evidence["points"]) == 5
    assert all(p["residual"] == pytest.approx(1.0) for p in result.evidence["points"])


def test_assumption_matters():
    # y is only real: sqrt(y**2) == y is false for negative y.
    assert _check("sqrt(y**2)", "y", allow_numeric=True).status is Status.FAIL


def test_numeric_only_agreement_needs_allow_numeric():
    blocked = _check("x**0.5", "sqrt(x)")
    assert blocked.status is Status.INDETERMINATE
    assert "allow_numeric=False" in blocked.reason
    assert blocked.evidence["transformed"]["expand"] == "-sqrt(x) + x**0.5"
    allowed = _check("x**0.5", "sqrt(x)", allow_numeric=True)
    assert allowed.status is Status.PASS
    assert allowed.evidence["method"] == "numeric"
    point = allowed.evidence["points"][0]
    assert point["residual"] <= point["tolerance"]


def test_tolerance_formula_uses_expected():
    # |a - b| = 1e-3, tolerance = 0 + 1e-3 * |b| with b = x + 1000 > 1000.
    result = _check("x + 1000.001", "x + 1000", allow_numeric=True, rtol=1e-6, atol=0.0)
    assert result.status is Status.PASS
    assert _check("x + 1000.1", "x + 1000", rtol=1e-6, atol=0.0).status is Status.FAIL


def test_integer_assumption_samples_integers():
    symbols = {"n": {"domain": [1, 5], "assumptions": ["integer", "positive"]}}
    result = _check("n**0.5", "sqrt(n)", symbols=symbols, allow_numeric=True)
    assert result.status is Status.PASS
    assert all(isinstance(p["values"]["n"], int) for p in result.evidence["points"])
    empty = {"n": {"domain": [0.2, 0.8], "assumptions": ["integer"]}}
    assert _check("n**0.5", "sqrt(n)", symbols=empty).status is Status.INDETERMINATE


def test_point_outside_domain_is_indeterminate():
    symbols = {"x": {"domain": [-1.0, 1.0], "assumptions": ["positive"]}}
    result = _check("x**0.5", "sqrt(x)", symbols=symbols, allow_numeric=True, n_points=50)
    assert result.status is Status.INDETERMINATE
    assert "outside the declared domain" in result.reason


@pytest.mark.parametrize(
    ("actual", "fragment"),
    [
        ("z + x", "undeclared name"),
        ("gamma(x)", "undeclared name"),
        ("__import__('os')", "forbidden token"),
        ("x.func", "outside SymPy expression syntax"),
        ("lambda: 1", "forbidden token"),
        ("x" * 1001, "longer than"),
        ("x == y", "relational"),
        ("x < y", "relational"),
        ("(x, y)", "not a scalar expression"),
        ("x +", "could not be parsed"),
        ("9**9**9", "constant exponent"),
        ("x**2000", "constant exponent"),
        ("", "non-empty str"),
        (3, "non-empty str"),
        ("1/(x - x)", "not finite"),
        ("sqrt(y)", "complex"),
        ("exp(1000*x)", "not finite"),
    ],
)
def test_bad_input_is_indeterminate(actual, fragment):
    result = _check(actual, "x")
    assert result.status is Status.INDETERMINATE
    assert fragment in result.reason
    json.dumps(result.to_dict(), allow_nan=False)


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"rtol": -1.0}, "rtol"),
        ({"atol": float("nan")}, "atol"),
        ({"rtol": True}, "rtol"),
        ({"atol": 10**400}, "atol"),
        ({"seed": 1.0}, "seed"),
        ({"n_points": 0}, "n_points"),
        ({"n_points": True}, "n_points"),
        ({"allow_numeric": 1}, "allow_numeric"),
    ],
)
def test_bad_controls_are_indeterminate(overrides, fragment):
    allow = overrides.pop("allow_numeric", False)
    result = _check("x", "x", allow_numeric=allow, **overrides)
    assert result.status is Status.INDETERMINATE
    assert fragment in result.reason


@pytest.mark.parametrize(
    ("symbols", "fragment"),
    [
        ({}, "non-empty dict"),
        ([], "non-empty dict"),
        ({"x": {"domain": [0, 1]}}, "domain and assumptions"),
        ({"x": {"domain": [0, 1], "assumptions": [], "colour": "red"}}, "unknown key"),
        ({"x": {"domain": [1, 0], "assumptions": []}}, "lo > hi"),
        ({"x": {"domain": [0], "assumptions": []}}, "[lo, hi]"),
        ({"x": {"domain": [0, float("inf")], "assumptions": []}}, "not finite"),
        ({"x": {"domain": [0, 1], "assumptions": ["prime"]}}, "unknown assumption"),
        ({"x": {"domain": [0, 1], "assumptions": "real"}}, "list of str"),
        ({"x": {"domain": [0, 1], "assumptions": [], "unit": 3}}, "unit"),
        ({"sin": {"domain": [0, 1], "assumptions": []}}, "reserved"),
        ({"x y": {"domain": [0, 1], "assumptions": []}}, "invalid symbol name"),
        ({1: {"domain": [0, 1], "assumptions": []}}, "invalid symbol name"),
    ],
)
def test_bad_schema_is_indeterminate(symbols, fragment):
    result = _check("x", "x", symbols=symbols)
    assert result.status is Status.INDETERMINATE
    assert fragment in result.reason


def test_controls_are_keyword_only_and_required():
    params = inspect.signature(check_equation_equivalent).parameters
    for name in ("symbols", "rtol", "atol", "seed", "n_points", "allow_numeric"):
        assert params[name].kind is inspect.Parameter.KEYWORD_ONLY
        assert params[name].default is inspect.Parameter.empty
    with pytest.raises(TypeError):
        check_equation_equivalent(actual="x", expected="x", symbols=SYMBOLS)  # type: ignore[call-arg]


def test_evidence_is_complete():
    evidence = _check("x + y", "x + 2*y").to_dict()["evidence"]
    for key in (
        "actual", "expected", "symbols", "parsed", "transformed", "points",
        "rtol", "atol", "seed", "n_points", "allow_numeric", "method", "status",
    ):  # fmt: skip
        assert key in evidence
    assert evidence["symbols"]["x"] == {
        "domain": [0.5, 2.0],
        "assumptions": ["positive", "real"],
        "unit": "m",
    }


def test_source_never_uses_sympify_eval_or_latex():
    source = inspect.getsource(eq_module)
    for banned in ("sympify(", "eval(", "exec(", "latex2sympy", "c5t.verification.packs.paper"):
        assert banned not in source


_SCRIPT = """
import json
from c5t.verification.packs.phys import check_equation_equivalent as c
S = {"x": {"domain": [0.5, 2.0], "assumptions": ["positive"]},
     "y": {"domain": [-1.0, 1.0], "assumptions": ["real"]}}
k = dict(symbols=S, rtol=1e-9, atol=1e-12, seed=11, n_points=8, allow_numeric=True)
print(json.dumps([c(actual=a, expected=b, **k).to_json() for a, b in
    [("x*y + y*x", "2*x*y"), ("x**0.5*y", "sqrt(x)*y"), ("x + y", "x - y")]]))
"""


def test_deterministic_across_hash_seeds():
    src_dirs = [
        str(Path(m.__file__).resolve().parents[4])
        for m in (c5t.verification.packs.common, c5t.verification.packs.phys)
    ]
    outputs = []
    for hash_seed in ("0", "12345"):
        env = {
            **os.environ,
            "PYTHONHASHSEED": hash_seed,
            "PYTHONPATH": os.pathsep.join(src_dirs),
        }
        run = run_tool(
            [sys.executable, "-c", _SCRIPT], capture_output=True, text=True, env=env, check=True
        )
        outputs.append(run.stdout)
    assert outputs[0] == outputs[1]
    statuses = [json.loads(r)["status"] for r in json.loads(outputs[0])]
    assert statuses == ["PASS", "PASS", "FAIL"]
