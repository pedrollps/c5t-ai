"""Equation equivalence: are two SymPy-syntax expressions the same function?

Input is **SymPy syntax** (``"m*a"``, ``"sin(x)**2 + cos(x)**2"``), never LaTeX:
turning LaTeX into SymPy belongs to ``c5t-paper``. Every symbol is declared
in a schema compatible with the paper's equation output::

    {"x": {"domain": [lo, hi], "assumptions": ["real", "positive"], "unit": "m"}}

``domain`` is a closed real interval the numeric points are drawn from;
``assumptions`` become SymPy assumptions on the symbol and are also checked on
every point; ``unit`` is optional and only echoed into evidence.

The verdict, in order:

1. Parse both strings restrictedly (character whitelist, no ``__``/``import``/
   ``lambda``, length cap, ``parse_expr`` over a minimal namespace with no
   builtins, bounded constant exponents). Anything wrong is ``INDETERMINATE``.
2. Symbolic: ``expand``, ``cancel``, ``together``, ``trigsimp`` on the
   difference (never full ``simplify``). Any of them reaching ``0`` is ``PASS``.
3. Numeric: ``n_points`` points from ``random.Random(seed)``. A point that
   breaks the declared domain/assumptions, or a non-finite/complex value, is
   ``INDETERMINATE``. ``abs(a - b) > atol + rtol * abs(b)`` at any point is
   ``FAIL`` (a counterexample). Agreement everywhere is ``PASS`` only when
   ``allow_numeric=True``; otherwise ``INDETERMINATE``.
"""

from __future__ import annotations

import hashlib
import math
import random
import re

import sympy
from sympy.parsing.sympy_parser import auto_number, parse_expr
from sympy.printing.str import StrPrinter

from c5t.verification.packs.common import OracleResult, Status, run_check, validate_equation_spec

__all__ = ["CHECK_ID", "SPEC_CHECK_ID", "check_equation_equivalent", "check_equation_spec"]

#: Dotted id this check reports under.
CHECK_ID = "equations.equivalent"

#: Dotted id of the EquationSpec check (roundtrip + equivalence).
SPEC_CHECK_ID = "equations.spec"

#: Longest expression accepted; longer strings are refused before parsing.
MAX_EXPRESSION_LENGTH = 1000

#: Largest |constant exponent| accepted, so ``9**9**9`` cannot hang the check.
MAX_EXPONENT = 1000

#: Most points a numeric check may ask for.
MAX_POINTS = 10_000

#: SymPy syntax only: names, numbers, arithmetic, calls. No quotes, brackets,
#: comparisons, ``^`` or ``=`` (relational input is refused, not guessed at).
_ALLOWED_CHARS = re.compile(r"[A-Za-z0-9_+\-*/().,\s]*")
_ATTRIBUTE = re.compile(r"\.\s*[A-Za-z_]")
_BANNED = ("__", "import", "lambda")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

#: The only callables/constants an expression may name besides its symbols.
_FUNCTIONS: dict[str, object] = {
    "sin": sympy.sin,
    "cos": sympy.cos,
    "tan": sympy.tan,
    "exp": sympy.exp,
    "log": sympy.log,
    "sqrt": sympy.sqrt,
    "Abs": sympy.Abs,
    "pi": sympy.pi,
}

#: What ``parse_expr``'s generated code calls; not user-facing names.
_CONSTRUCTORS: dict[str, object] = {
    "Integer": sympy.Integer,
    "Float": sympy.Float,
    "Rational": sympy.Rational,
    "Add": sympy.Add,
    "Mul": sympy.Mul,
    "Pow": sympy.Pow,
}

#: Assumption name -> predicate a sampled point must satisfy.
_ASSUMPTIONS = {
    "real": lambda v: True,
    "positive": lambda v: v > 0,
    "negative": lambda v: v < 0,
    "nonnegative": lambda v: v >= 0,
    "nonpositive": lambda v: v <= 0,
    "nonzero": lambda v: v != 0,
    "integer": lambda v: float(v).is_integer(),
}

_SCHEMA_KEYS = {"domain", "assumptions", "unit"}
_TRANSFORMS = (
    ("expand", sympy.expand),
    ("cancel", sympy.cancel),
    ("together", sympy.together),
    ("trigsimp", sympy.trigsimp),
)


class _Indeterminate(Exception):
    """Internal: stop with an INDETERMINATE verdict and this reason."""


class _StablePrinter(StrPrinter):
    """``str`` with Add terms sorted by text: SymPy breaks some ordering ties
    (``x**0.5`` vs ``sqrt(x)``) by hash, which would vary with PYTHONHASHSEED."""

    def _print_Add(self, expr: sympy.Add, order: str | None = None) -> str:
        terms = sorted(self._print(t) for t in expr.args)
        return " + ".join(terms).replace("+ -", "- ")


def _text(expr: sympy.Basic) -> str:
    return _StablePrinter().doprint(expr)


def _number(value: object, field: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Indeterminate(f"{field} must be a number")
    try:
        number = float(value)
    except OverflowError:
        raise _Indeterminate(f"{field} is not finite") from None
    if not math.isfinite(number):
        raise _Indeterminate(f"{field} is not finite")
    if minimum is not None and number < minimum:
        raise _Indeterminate(f"{field} must be >= {minimum:g}")
    return number


def _validate_name(name):
    if not isinstance(name, str) or not _NAME.fullmatch(name) or len(name) > 64:
        raise _Indeterminate(f"invalid symbol name {name!r}")
    if name in _FUNCTIONS or name in _CONSTRUCTORS or any(b in name for b in _BANNED):
        raise _Indeterminate(f"symbol name {name!r} is reserved")


def _validate_keys(name, spec):
    if not isinstance(spec, dict) or not {"domain", "assumptions"} <= set(spec):
        raise _Indeterminate(f"symbol {name!r} must declare domain and assumptions")
    extra = sorted(str(k) for k in set(spec) - _SCHEMA_KEYS)
    if extra:
        raise _Indeterminate(f"symbol {name!r} has unknown key(s): {', '.join(extra)}")


def _domain_bounds(name, spec):
    domain = spec["domain"]
    if not isinstance(domain, (list, tuple)) or len(domain) != 2:
        raise _Indeterminate(f"symbol {name!r} domain must be [lo, hi]")
    lo = _number(domain[0], f"{name}.domain[0]")
    hi = _number(domain[1], f"{name}.domain[1]")
    if lo > hi:
        raise _Indeterminate(f"symbol {name!r} domain has lo > hi")
    return lo, hi


def _symbol_flags(name, spec):
    assumptions = spec["assumptions"]
    if not isinstance(assumptions, (list, tuple)) or not all(
        isinstance(a, str) for a in assumptions
    ):
        raise _Indeterminate(f"symbol {name!r} assumptions must be a list of str")
    unknown = sorted(set(assumptions) - set(_ASSUMPTIONS))
    if unknown:
        raise _Indeterminate(f"symbol {name!r} has unknown assumption(s): {', '.join(unknown)}")
    unit = spec.get("unit")
    if unit is not None and not isinstance(unit, str):
        raise _Indeterminate(f"symbol {name!r} unit must be a str")
    flags = sorted(set(assumptions))
    return flags, unit


def _schema(symbols: object) -> tuple[dict[str, sympy.Symbol], dict[str, dict[str, object]]]:
    """Validate the symbol schema; return SymPy symbols and a JSON-safe copy."""
    if not isinstance(symbols, dict) or not symbols:
        raise _Indeterminate("symbols must be a non-empty dict")
    made: dict[str, sympy.Symbol] = {}
    clean: dict[str, dict[str, object]] = {}
    for name in sorted(symbols, key=str):
        spec = symbols[name]
        _validate_name(name)
        _validate_keys(name, spec)
        lo, hi = _domain_bounds(name, spec)
        flags, unit = _symbol_flags(name, spec)
        made[name] = sympy.Symbol(name, **dict.fromkeys(flags, True))
        clean[name] = {"domain": [lo, hi], "assumptions": flags}
        if unit is not None:
            clean[name]["unit"] = unit
    return made, clean


def _validate_expression(text, field):
    if not isinstance(text, str) or not text.strip():
        raise _Indeterminate(f"{field} must be a non-empty str")
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise _Indeterminate(f"{field} is longer than {MAX_EXPRESSION_LENGTH} characters")
    if any(b in text for b in _BANNED):
        raise _Indeterminate(f"{field} contains a forbidden token")
    if any(c in text for c in "=<>"):
        raise _Indeterminate(f"{field} is relational; expected an expression")
    if not _ALLOWED_CHARS.fullmatch(text) or _ATTRIBUTE.search(text):
        raise _Indeterminate(f"{field} contains characters outside SymPy expression syntax")


def _parse(text: object, field: str, made: dict[str, sympy.Symbol]) -> sympy.Expr:
    """Parse one SymPy-syntax string over declared symbols only; never raises out."""
    _validate_expression(text, field)

    def namespace() -> dict[str, object]:
        return {"__builtins__": {}, **_CONSTRUCTORS, **_FUNCTIONS, **made}

    try:
        raw = parse_expr(
            text, local_dict={}, global_dict=namespace(), transformations=(auto_number,),
            evaluate=False,
        )  # fmt: skip
        for node in sympy.preorder_traversal(raw):
            if isinstance(node, sympy.Pow) and not node.exp.free_symbols:
                bound = complex(node.exp.evalf())
                if not abs(bound) <= MAX_EXPONENT:
                    raise _Indeterminate(f"{field} has a constant exponent above {MAX_EXPONENT}")
        expr = parse_expr(
            text, local_dict={}, global_dict=namespace(), transformations=(auto_number,)
        )
    except _Indeterminate:
        raise
    except NameError as exc:
        raise _Indeterminate(f"{field} uses an undeclared name: {exc}") from None
    except Exception as exc:  # SyntaxError, TypeError, ...: a gap, not a verdict
        raise _Indeterminate(f"{field} could not be parsed: {type(exc).__name__}") from None
    if not isinstance(expr, sympy.Expr):
        raise _Indeterminate(f"{field} is not a scalar expression ({type(expr).__name__})")
    return expr


def _value(expr: sympy.Expr, point: dict[sympy.Symbol, sympy.Number]) -> float:
    try:
        number = complex(expr.evalf(30, subs=point))
    except (TypeError, ValueError):
        raise _Indeterminate("expression did not evaluate to a number") from None
    if not (math.isfinite(number.real) and math.isfinite(number.imag)):
        raise _Indeterminate("expression is not finite at a sampled point")
    if number.imag != 0:
        raise _Indeterminate("expression is complex at a sampled point")
    return number.real


def _sample(rng: random.Random, clean: dict[str, dict[str, object]]) -> dict[str, int | float]:
    point: dict[str, int | float] = {}
    for name, spec in clean.items():
        lo, hi = spec["domain"]
        if "integer" in spec["assumptions"]:
            if math.ceil(lo) > math.floor(hi):
                raise _Indeterminate(f"symbol {name!r} domain contains no integer")
            point[name] = rng.randint(math.ceil(lo), math.floor(hi))
        else:
            point[name] = rng.uniform(lo, hi)
    return point


def _sampling_options(rtol, atol, seed, n_points, allow_numeric, evidence):
    rtol_f = _number(rtol, "rtol", minimum=0.0)
    atol_f = _number(atol, "atol", minimum=0.0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise _Indeterminate("seed must be an int")
    if isinstance(n_points, bool) or not isinstance(n_points, int):
        raise _Indeterminate("n_points must be an int")
    if not 1 <= n_points <= MAX_POINTS:
        raise _Indeterminate(f"n_points must be in [1, {MAX_POINTS}]")
    if not isinstance(allow_numeric, bool):
        raise _Indeterminate("allow_numeric must be a bool")
    evidence.update(rtol=rtol_f, atol=atol_f, seed=seed, n_points=n_points)
    evidence["allow_numeric"] = allow_numeric
    return rtol_f, atol_f


def _symbolic_verdict(a, b, evidence, verdict):
    difference = a - b
    transformed: dict[str, str] = {}
    evidence["transformed"] = transformed
    for name, transform in _TRANSFORMS:
        form = transform(difference)
        transformed[name] = _text(form)
        if form == 0:
            evidence["method"] = f"symbolic:{name}"
            return verdict(Status.PASS)
    return None


def _validate_point(point, clean, points):
    for name, value in point.items():
        broken = [flag for flag in clean[name]["assumptions"] if not _ASSUMPTIONS[flag](value)]
        if broken:
            points.append({"values": point})
            raise _Indeterminate(
                f"point {name}={value!r} is outside the declared domain "
                f"(violates {', '.join(broken)})"
            )


def _compare_point(made, point, a, b, atol_f, rtol_f, points, mismatches):
    subs = {
        made[n]: sympy.Integer(v) if isinstance(v, int) else sympy.Float(v)
        for n, v in point.items()
    }
    va, vb = _value(a, subs), _value(b, subs)
    residual = abs(va - vb)
    tolerance = atol_f + rtol_f * abs(vb)
    if not (math.isfinite(residual) and math.isfinite(tolerance)):
        raise _Indeterminate("residual or tolerance overflowed")
    agree = residual <= tolerance
    mismatches += not agree
    points.append(
        {
            "values": point,
            "actual": va,
            "expected": vb,
            "residual": residual,
            "tolerance": tolerance,
            "agree": agree,
        }
    )
    return mismatches


def _numeric_mismatches(seed, n_points, clean, made, a, b, atol_f, rtol_f, evidence):
    evidence["method"] = "numeric"
    rng = random.Random(seed)  # noqa: S311 - seeded numerical quadrature samples
    points: list[dict[str, object]] = []
    evidence["points"] = points
    mismatches = 0
    for _ in range(n_points):
        point = _sample(rng, clean)
        _validate_point(point, clean, points)
        mismatches = _compare_point(made, point, a, b, atol_f, rtol_f, points, mismatches)
    return mismatches


def _check(
    actual: object,
    expected: object,
    symbols: object,
    rtol: object,
    atol: object,
    seed: object,
    n_points: object,
    allow_numeric: object,
) -> OracleResult:
    evidence: dict[str, object] = {
        "actual": actual if isinstance(actual, str) else f"<{type(actual).__name__}>",
        "expected": expected if isinstance(expected, str) else f"<{type(expected).__name__}>",
        "method": None,
        "points": [],
    }

    def verdict(status: Status, reason: str | None = None) -> OracleResult:
        evidence["status"] = status.value
        return OracleResult(check=CHECK_ID, status=status, evidence=evidence, reason=reason)

    try:
        rtol_f, atol_f = _sampling_options(rtol, atol, seed, n_points, allow_numeric, evidence)

        made, clean = _schema(symbols)
        evidence["symbols"] = clean
        a = _parse(actual, "actual", made)
        b = _parse(expected, "expected", made)
        evidence["parsed"] = {"actual": _text(a), "expected": _text(b)}

        problem = _symbolic_verdict(a, b, evidence, verdict)
        if problem is not None:
            return problem

        mismatches = _numeric_mismatches(
            seed, n_points, clean, made, a, b, atol_f, rtol_f, evidence
        )
    except _Indeterminate as exc:
        return verdict(Status.INDETERMINATE, str(exc))

    if mismatches:
        return verdict(
            Status.FAIL, f"expressions differ at {mismatches} of {n_points} sampled point(s)"
        )
    if allow_numeric:
        return verdict(Status.PASS)
    return verdict(
        Status.INDETERMINATE,
        "not proven symbolically; numeric agreement only and allow_numeric=False",
    )


def _validate_spec(spec):
    if isinstance(spec, dict) and isinstance(spec.get("symbols"), dict):
        target = spec.get("target")
        if isinstance(target, str) and target not in spec["symbols"]:
            return OracleResult(
                check=SPEC_CHECK_ID,
                status=Status.INDETERMINATE,
                evidence={"target": str(target)},
                reason="target_undeclared",
            )
    errors = validate_equation_spec(spec)
    if errors:
        return OracleResult(
            check=SPEC_CHECK_ID,
            status=Status.INDETERMINATE,
            evidence={"errors": errors},
            reason="invalid_spec: " + "; ".join(errors),
        )
    if not (isinstance(spec, dict)):
        raise AssertionError("validated inputs missing or invalid")
    return None


def _check_spec(
    spec: object,
    expected: object,
    rtol: object,
    atol: object,
    seed: object,
    n_points: object,
    allow_numeric: object,
) -> OracleResult:
    problem = _validate_spec(spec)
    if problem is not None:
        return problem
    source = spec["source"]
    evidence: dict[str, object] = {"ledger_id": source["ledger_id"], "target": spec["target"]}
    claimed = source["spec_srepr_sha256"]
    roundtrip: dict[str, object] = {"claimed_sha256": claimed}
    evidence["roundtrip"] = roundtrip
    # Plain Symbols: the producer hashed srepr over assumption-free symbols.
    plain = {name: sympy.Symbol(name) for name in spec["symbols"]}
    try:
        parsed = _parse(spec["expr"], "spec.expr", plain)
    except _Indeterminate as exc:
        roundtrip.update(ok=False, error=str(exc))
    else:
        digest = hashlib.sha256(sympy.srepr(parsed).encode("utf-8")).hexdigest()
        roundtrip.update(ok=digest == claimed, computed_sha256=digest)
    if not roundtrip["ok"]:
        return OracleResult(
            check=SPEC_CHECK_ID,
            status=Status.INDETERMINATE,
            evidence=evidence,
            reason="spec_roundtrip_mismatch",
        )
    inner = check_equation_equivalent(
        actual=expected,  # type: ignore[arg-type]
        expected=spec["expr"],
        symbols=spec["symbols"],
        rtol=rtol,  # type: ignore[arg-type]
        atol=atol,  # type: ignore[arg-type]
        seed=seed,  # type: ignore[arg-type]
        n_points=n_points,  # type: ignore[arg-type]
        allow_numeric=allow_numeric,  # type: ignore[arg-type]
    )
    evidence["equivalence"] = inner.evidence
    return OracleResult(
        check=SPEC_CHECK_ID, status=inner.status, evidence=evidence, reason=inner.reason
    )


def check_equation_spec(
    spec: dict[str, object],
    expected_expr: str,
    *,
    rtol: float,
    atol: float,
    seed: int,
    n_points: int,
    allow_numeric: bool,
) -> OracleResult:
    """Check a paper's exported EquationSpec against a code expression.

    The spec is validated (:func:`c5t.verification.packs.common.validate_equation_spec`), its
    ``expr`` is re-parsed and ``sha256(srepr)`` must equal
    ``source.spec_srepr_sha256`` (else INDETERMINATE ``spec_roundtrip_mismatch``),
    then :func:`check_equation_equivalent` decides ``expr`` vs ``expected_expr``
    over the spec's declared symbols. ``target`` is evidence only; it is never part
    of the comparison, and one that is not a declared symbol is INDETERMINATE
    ``target_undeclared``. Reports under :data:`SPEC_CHECK_ID`.
    """
    return run_check(
        SPEC_CHECK_ID, _check_spec, spec, expected_expr, rtol, atol, seed, n_points, allow_numeric
    )


def check_equation_equivalent(
    *,
    actual: str,
    expected: str,
    symbols: dict[str, dict[str, object]],
    rtol: float,
    atol: float,
    seed: int,
    n_points: int,
    allow_numeric: bool,
) -> OracleResult:
    """Decide whether two SymPy-syntax expressions are equivalent.

    Every control is keyword-only and required. Returns PASS (symbolic proof, or
    numeric agreement with ``allow_numeric=True``), FAIL (a numeric
    counterexample inside the declared domain) or INDETERMINATE (anything else),
    under :data:`CHECK_ID`, through :func:`c5t.verification.packs.common.run_check`.
    """
    return run_check(
        CHECK_ID, _check, actual, expected, symbols, rtol, atol, seed, n_points, allow_numeric
    )
