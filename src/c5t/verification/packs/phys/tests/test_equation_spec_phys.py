"""check_equation_spec tests: real SymPy and the real common validator."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest
import sympy

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import SPEC_CHECK_ID, check_equation_spec

CONTROLS = {"rtol": 1e-9, "atol": 1e-12, "seed": 7, "n_points": 5, "allow_numeric": False}


def _spec(expr="m*a", target="F", **extra):
    symbols = {
        "F": {"domain": [-10.0, 10.0], "assumptions": ["real"]},
        "m": {"domain": [0.5, 2.0], "assumptions": ["real", "positive"]},
        "a": {"domain": [-1.0, 1.0], "assumptions": ["real"]},
    }
    digest = hashlib.sha256(
        sympy.srepr(sympy.sympify(expr, locals={k: sympy.Symbol(k) for k in symbols})).encode()
    ).hexdigest()
    spec = {
        "schema": "c5t.equation/2",
        "target": target,
        "expr": expr,
        "symbols": symbols,
        "source": {"ledger_id": "eq-1", "latex_sha256": "0" * 64, "spec_srepr_sha256": digest},
    }
    return {**spec, **extra}


def test_matching_code_passes():
    r = check_equation_spec(_spec(), "a*m", **CONTROLS)
    assert r.check == SPEC_CHECK_ID
    assert r.status is Status.PASS


def test_divergent_code_fails_with_counterexample():
    r = check_equation_spec(_spec(), "m*a + 1", **CONTROLS)
    assert r.status is Status.FAIL
    assert r.evidence["equivalence"]["points"][0]["residual"] == pytest.approx(1.0)


def test_tampered_expr_is_roundtrip_mismatch():
    spec = _spec()
    spec["expr"] = "m*a + a"
    r = check_equation_spec(spec, "m*a + a", **CONTROLS)
    assert r.status is Status.INDETERMINATE
    assert r.reason == "spec_roundtrip_mismatch"


def test_undeclared_target_is_indeterminate():
    r = check_equation_spec(_spec(target="z"), "m*a", **CONTROLS)
    assert r.status is Status.INDETERMINATE
    assert r.reason == "target_undeclared"


def test_invalid_spec_is_indeterminate():
    spec = _spec()
    del spec["source"]
    r = check_equation_spec(spec, "m*a", **CONTROLS)
    assert r.status is Status.INDETERMINATE
    assert r.reason.startswith("invalid_spec")


def test_bare_expression_target_none_passes():
    r = check_equation_spec(_spec(expr="m*a - F", target=None), "a*m - F", **CONTROLS)
    assert r.status is Status.PASS
    assert r.evidence["target"] is None


def test_scale_error_fails_with_paper_relative_tolerance():
    controls = {"rtol": 0.5, "atol": 0.0, "seed": 7, "n_points": 5, "allow_numeric": True}
    r = check_equation_spec(_spec(expr="m*a", target=None), "1000000*m*a", **controls)
    assert r.status is Status.FAIL, (r.status, r.reason, r.evidence)


def test_target_is_not_part_of_calculation():
    spec = _spec(expr="m*a", target="m")
    assert check_equation_spec(spec, "a*m", **CONTROLS).status is Status.PASS


def test_evidence_deterministic_and_json_safe():
    one = check_equation_spec(_spec(), "m*a + 1", **CONTROLS)
    two = check_equation_spec(copy.deepcopy(_spec()), "m*a + 1", **CONTROLS)
    assert json.dumps(one.evidence, sort_keys=True) == json.dumps(two.evidence, sort_keys=True)
