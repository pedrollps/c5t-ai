"""EquationSpec structural validation: every rule refuses by name."""

from __future__ import annotations

import copy
import sys

import pytest

from c5t.core.process import run_tool
from c5t.verification.packs.common import SCHEMA, validate_equation_spec, validate_symbol

GOOD = {
    "schema": SCHEMA,
    "target": None,
    "expr": "m*a",
    "symbols": {
        "m": {"domain": [0.1, 10.0], "assumptions": ["positive"], "unit": "kg"},
        "a": {"domain": [-5, 5], "assumptions": [], "unit": None},
    },
    "source": {"ledger_id": "pdf:x#eq:f", "latex_sha256": "a" * 64, "spec_srepr_sha256": "b" * 64},
}


def _with(path: tuple[str, ...], value: object) -> dict:
    spec = copy.deepcopy(GOOD)
    target = spec
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return spec


def test_a_good_spec_has_no_errors() -> None:
    assert validate_equation_spec(GOOD) == []


def test_a_declared_target_and_the_reserved_kind_are_valid() -> None:
    spec = _with(("target",), "a")
    spec["target_kind"] = "symbol"
    assert validate_equation_spec(spec) == []


@pytest.mark.parametrize(
    ("domain", "assumptions", "fragment"),
    [
        ([-5.0, 5.0], ["positive"], "positive requires"),
        ([-5.0, 5.0], ["nonnegative"], "nonnegative requires"),
        ([-5.0, 5.0], ["negative"], "negative requires"),
        ([-5.0, 5.0], ["nonpositive"], "nonpositive requires"),
        ([-1.0, 1.0], ["nonzero"], "nonzero domain"),
        ([-5.0, 5.0], ["positive", "negative"], "contradictory"),
        ([-5.0, 5.0], ["positive", "nonpositive"], "contradictory"),
        ([-5.0, 5.0], ["negative", "nonnegative"], "contradictory"),
        ([0.1, 0.9], ["integer"], "no integer"),
    ],
)
def test_assumptions_must_match_the_declared_domain(
    domain: list[float], assumptions: list[str], fragment: str
) -> None:
    spec = _with(("symbols", "m", "domain"), domain)
    spec["symbols"]["m"]["assumptions"] = assumptions
    errors = validate_equation_spec(spec)
    assert any(fragment in error for error in errors), errors


def test_a_valid_positive_domain_is_accepted() -> None:
    spec = _with(("symbols", "m", "assumptions"), ["positive", "real"])
    assert validate_equation_spec(spec) == []


def test_unit_may_be_omitted() -> None:
    spec = copy.deepcopy(GOOD)
    del spec["symbols"]["a"]["unit"]
    assert validate_equation_spec(spec) == []


@pytest.mark.parametrize(
    ("spec", "fragment"),
    [
        ([], "JSON object"),
        ({k: v for k, v in GOOD.items() if k != "expr"}, "missing key 'expr'"),
        (_with(("extra",), 1), "unknown key 'extra'"),
        (_with(("schema",), "c5t.equation/1"), "schema must be"),
        ({k: v for k, v in GOOD.items() if k != "target"}, "missing key 'target'"),
        (_with(("target",), "zz"), "declared symbol"),
        (_with(("target",), 3), "declared symbol"),
        (_with(("target_kind",), "function"), "target_kind"),
        (_with(("target_kind",), ["symbol"]), "target_kind"),
        (_with(("expr",), " "), "expr must be"),
        (_with(("expr",), "x" * 2001), "expr must be"),
        (_with(("expr",), 3), "expr must be"),
        (_with(("symbols",), {}), "non-empty object"),
        (_with(("symbols",), []), "non-empty object"),
        (_with(("symbols", "m", "domain"), [1.0]), "domain"),
        (_with(("symbols", "m", "domain"), [2.0, 1.0]), "lo < hi"),
        (_with(("symbols", "m", "domain"), [1.0, 1.0]), "lo < hi"),
        (_with(("symbols", "m", "domain"), [0.0, float("inf")]), "finite"),
        (_with(("symbols", "m", "domain"), [0.0, float("nan")]), "finite"),
        (_with(("symbols", "m", "domain"), [False, 1.0]), "finite"),
        (_with(("symbols", "m", "domain"), (0.0, 1.0)), "domain"),
        (_with(("symbols", "m", "assumptions"), ["complex"]), "unknown assumption"),
        (_with(("symbols", "m", "assumptions"), "positive"), "list of str"),
        (_with(("symbols", "m", "unit"), 5), "unit must be"),
        (_with(("symbols", "m", "color"), "red"), "unknown key 'color'"),
        (_with(("symbols", "m"), "kg"), "must be an object"),
        (_with(("symbols", "1m"), GOOD["symbols"]["m"]), "ident must match"),
        (_with(("symbols", "lambda"), GOOD["symbols"]["m"]), "ident must match"),
        (_with(("symbols", "x" * 65), GOOD["symbols"]["m"]), "ident must match"),
        (_with(("symbols", "m\n"), GOOD["symbols"]["m"]), "ident must match"),
        (_with(("source",), "pdf:x"), "source must be an object"),
        (_with(("source", "ledger_id"), ""), "ledger_id"),
        (_with(("source", "latex_sha256"), "A" * 64), "latex_sha256"),
        (_with(("source", "spec_srepr_sha256"), "b" * 63), "spec_srepr_sha256"),
        (_with(("source", "extra"), "x"), "unknown key 'extra'"),
    ],
)
def test_a_bad_spec_is_named(spec: object, fragment: str) -> None:
    errors = validate_equation_spec(spec)
    assert errors
    assert any(fragment in error for error in errors), errors


def test_missing_symbol_keys_are_reported() -> None:
    errors = validate_symbol("x", {})
    assert any("missing key 'domain'" in e for e in errors)
    assert any("missing key 'assumptions'" in e for e in errors)


def test_a_non_string_ident_is_refused() -> None:
    assert validate_symbol(3, {"domain": [0, 1], "assumptions": []})


def test_validation_does_not_import_sympy() -> None:
    code = (
        "import sys; from c5t.verification.packs.common import validate_equation_spec; "
        "validate_equation_spec({}); sys.exit('sympy' in sys.modules)"
    )
    assert run_tool([sys.executable, "-c", code], check=False).returncode == 0
