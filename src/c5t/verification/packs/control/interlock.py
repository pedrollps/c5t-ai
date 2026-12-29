"""Interlock / guard logic: can the declared guards ever admit an unsafe state?

The caller declares typed variables, a list of guards (what the interlock logic
guarantees always holds) and one unsafe-state query. Z3 decides whether
``guards AND unsafe`` is satisfiable:

* ``unsat``: no state satisfies the guards and the unsafe query (and both are
  satisfiable alone): ``PASS``;
* ``sat``: a counterexample exists: ``FAIL`` with the model;
* ``unknown`` (timeout, incomplete theory): ``INDETERMINATE``.

Formulas are a small JSON-shaped language, never Python source -- nothing is
evaluated. An expression is a variable name (``str``), a number (``int`` or
finite ``float``; ``bool`` is the literal ``true``/``false``), or a list
``[op, arg, ...]``:

* Boolean: ``and``, ``or`` (one or more args), ``not`` (one), ``implies`` (two);
* comparison of two numeric args: ``<``, ``<=``, ``>``, ``>=``, ``==``, ``!=``
  (``==``/``!=`` also compare two Boolean args);
* linear arithmetic: ``+`` (one or more), ``-`` (one: negation, or two), and
  ``*`` (two, at least one a number literal: the theory stays linear).

Variable sorts are ``"bool"``, ``"int"`` and ``"real"``. Floats become exact
rationals (``Fraction(float)``), so the query is exactly what was declared.
Semantics are exact real/integer arithmetic (``semantics: "real_arithmetic"``),
not IEEE-754: floating-point rounding and overflow are out of scope.

Before the combined query, ``SAT(guards)`` and ``SAT(unsafe)`` are checked
separately: ``UNSAT`` there is ``INDETERMINATE`` (``vacuous_guards`` /
``vacuous_unsafe``), so a ``PASS`` is never vacuous. Every solver runs with
``random_seed = 0`` and ``set("timeout", timeout_ms)``; Z3 version, seed and
timeout are in the evidence. The verdict is deterministic; the counterexample
model of a ``FAIL`` may differ between Z3 versions.
"""

from __future__ import annotations

import math
from fractions import Fraction

import z3

from c5t.verification.packs.common import OracleResult, Status, run_check

from ._inputs import safe_repr

__all__ = ["INTERLOCK_CHECK_ID", "SORTS", "check_interlock"]

#: Dotted check id this module reports under.
INTERLOCK_CHECK_ID = "control.interlock"

#: Exact real arithmetic (Z3 Int/Real), not IEEE-754: float boundary behavior is out of scope.
SEMANTICS = "real_arithmetic"

#: Fixed Z3 seed. The verdict does not depend on it; only which counterexample
#: model Z3 picks may vary between Z3 versions (the version is in the evidence).
RANDOM_SEED = 0

#: Declarable variable sorts.
SORTS: tuple[str, ...] = ("bool", "int", "real")

_BOOL_OPS = {"and", "or", "not", "implies"}
_COMPARE_OPS = {"<", "<=", ">", ">=", "==", "!="}
_ARITH_OPS = {"+", "-", "*"}


class _Invalid(ValueError):
    """A malformed declaration; ``path`` says where."""

    def __init__(self, message: str, path: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


def _literal_term(expr, env, path):
    if isinstance(expr, bool):
        return z3.BoolVal(expr), "bool"
    if isinstance(expr, int):
        return z3.IntVal(expr), "num"
    if isinstance(expr, float):
        if not math.isfinite(expr):
            raise _Invalid("non-finite number", path)
        return z3.RealVal(Fraction(expr)), "num"
    if isinstance(expr, str):
        if expr not in env:
            raise _Invalid(f"undeclared variable {expr!r}", path)
        term = env[expr]
        return term, "bool" if z3.is_bool(term) else "num"
    return None


def _boolean_term(op, args, need, terms):
    arity = {"not": len(args) == 1, "implies": len(args) == 2}.get(op, len(args) >= 1)
    need(arity, "bool")
    if op == "not":
        return z3.Not(terms[0]), "bool"
    if op == "implies":
        return z3.Implies(terms[0], terms[1]), "bool"
    return (z3.And if op == "and" else z3.Or)(*terms), "bool"


def _comparison_term(op, args, sorts, path, terms):
    if len(args) != 2:
        raise _Invalid(f"{op!r} takes two arguments", path)
    if len(sorts) != 1 or (sorts == {"bool"} and op not in {"==", "!="}):
        raise _Invalid(f"{op!r} cannot compare these argument sorts", path)
    a, b = terms
    result = {
        "<": lambda: a < b,
        "<=": lambda: a <= b,
        ">": lambda: a > b,
        ">=": lambda: a >= b,
        "==": lambda: a == b,
        "!=": lambda: a != b,
    }[op]()
    return result, "bool"


def _arithmetic_term(op, args, need, terms, raw, path):
    if op == "+":
        need(len(args) >= 1, "num")
        return z3.Sum(*terms), "num"
    if op == "-":
        need(len(args) in (1, 2), "num")
        return (-terms[0] if len(args) == 1 else terms[0] - terms[1]), "num"
    need(len(args) == 2, "num")
    if not any(isinstance(arg, (int, float)) and not isinstance(arg, bool) for arg in raw):
        raise _Invalid("'*' needs a number literal on one side (linear only)", path)
    return terms[0] * terms[1], "num"


def _validate_operator(expr, path):
    if not isinstance(expr, list) or not expr or not isinstance(expr[0], str):
        raise _Invalid(f"expected a name, a number or [op, ...], got {safe_repr(expr)}", path)


def _parse(expr: object, env: dict[str, z3.ExprRef], path: str) -> tuple[z3.ExprRef, str]:
    """Build one Z3 term; return ``(term, "bool" | "num")``."""
    problem = _literal_term(expr, env, path)
    if problem is not None:
        return problem
    _validate_operator(expr, path)

    op, raw = expr[0], expr[1:]
    args = [_parse(arg, env, f"{path}[{i + 1}]") for i, arg in enumerate(raw)]
    terms = [term for term, _ in args]
    sorts = {sort for _, sort in args}

    def need(count_ok: bool, sort: str) -> None:
        if not count_ok:
            raise _Invalid(f"wrong number of arguments for {op!r}: {len(args)}", path)
        if sorts - {sort}:
            raise _Invalid(f"{op!r} needs {sort} arguments", path)

    if op in _BOOL_OPS:
        return _boolean_term(op, args, need, terms)
    if op in _COMPARE_OPS:
        return _comparison_term(op, args, sorts, path, terms)
    if op in _ARITH_OPS:
        return _arithmetic_term(op, args, need, terms, raw, path)
    raise _Invalid(f"unknown operator {op!r}", path)


def _model_value(value: z3.ExprRef) -> object:
    """A model value as JSON: bool, int, or an exact rational as ``"p/q"``."""
    if z3.is_true(value) or z3.is_false(value):
        return z3.is_true(value)
    if z3.is_int_value(value):
        return value.as_long()
    if z3.is_rational_value(value):
        fraction = value.as_fraction()
        return str(fraction)
    return str(value)  # e.g. an algebraic number


def _validate_solver_inputs(timeout_ms, variables, evidence, invalid):
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or timeout_ms <= 0:
        evidence["timeout_ms_repr"] = safe_repr(timeout_ms)
        return invalid("invalid timeout_ms: expected a positive int")
    if not isinstance(variables, dict) or not variables:
        evidence["variables_repr"] = safe_repr(variables)
        return invalid("variables must be a non-empty dict of name -> sort")
    return None


def _variable_environment(variables, evidence, invalid):
    env: dict[str, z3.ExprRef] = {}
    for name in sorted(variables, key=str):
        sort = variables[name]
        if not isinstance(name, str) or not name.isidentifier() or sort not in SORTS:
            evidence["variable"] = {"name": safe_repr(name), "sort": safe_repr(sort)}
            evidence["sorts"] = list(SORTS)
            return invalid("each variable needs an identifier name and a sort in SORTS")
        env[name] = {"bool": z3.Bool, "int": z3.Int, "real": z3.Real}[sort](name)
    return env


def _guard_formulas(guards, env, unsafe, evidence, invalid):
    try:
        guard_terms = [_parse(g, env, f"guards[{i}]") for i, g in enumerate(guards)]
        unsafe_term = _parse(unsafe, env, "unsafe")
        named = [(f"guards[{i}]", term) for i, term in enumerate(guard_terms)]
        for where, (_, sort) in [*named, ("unsafe", unsafe_term)]:
            if sort != "bool":
                raise _Invalid("must be a Boolean expression", where)
    except _Invalid as exc:
        evidence["error"] = {"path": exc.path, "message": str(exc)}
        return invalid(f"invalid formula: {exc}")
    return guard_terms, unsafe_term


def _check_vacuity(guard_list, unsafe_term, run_solver, evidence, invalid):
    for label, terms, reason in (
        ("guards_sat", guard_list, "vacuous_guards"),
        ("unsafe_sat", [unsafe_term[0]], "vacuous_unsafe"),
    ):
        solver, answer = run_solver(*terms)
        evidence[label] = str(answer)
        if answer == z3.unsat:
            return invalid(reason)
        if answer != z3.sat:
            evidence["reason_unknown"] = solver.reason_unknown()
            return invalid(f"solver returned unknown: {solver.reason_unknown()}")
    return None


def _interlock_verdict(guard_list, unsafe_term, run_solver, env, evidence, invalid):
    solver, answer = run_solver(*guard_list, unsafe_term[0])
    evidence["query"] = "guards AND unsafe"
    evidence["smt2"] = solver.to_smt2()
    evidence["solver_result"] = str(answer)
    if answer == z3.unsat:
        return OracleResult(check=INTERLOCK_CHECK_ID, status=Status.PASS, evidence=evidence)
    if answer == z3.sat:
        model = solver.model()
        counterexample = {
            name: _model_value(model.eval(term, model_completion=True))
            for name, term in env.items()
        }
        evidence["counterexample"] = counterexample
        return OracleResult(
            check=INTERLOCK_CHECK_ID,
            status=Status.FAIL,
            value=counterexample,
            evidence=evidence,
            reason="the guards admit the unsafe state; see the counterexample",
        )
    evidence["reason_unknown"] = solver.reason_unknown()
    return invalid(f"solver returned unknown: {solver.reason_unknown()}")


def _check(variables, guards, unsafe, timeout_ms, solver_factory) -> OracleResult:
    evidence: dict[str, object] = {}

    def invalid(reason: str) -> OracleResult:
        return OracleResult(
            check=INTERLOCK_CHECK_ID, status=Status.INDETERMINATE, evidence=evidence, reason=reason
        )

    problem = _validate_solver_inputs(timeout_ms, variables, evidence, invalid)
    if problem is not None:
        return problem
    parsed = _variable_environment(variables, evidence, invalid)
    if isinstance(parsed, OracleResult):
        return parsed
    env = parsed
    if not isinstance(guards, list):
        evidence["guards_repr"] = safe_repr(guards)
        return invalid("guards must be a list of expressions")

    parsed = _guard_formulas(guards, env, unsafe, evidence, invalid)
    if isinstance(parsed, OracleResult):
        return parsed
    guard_terms, unsafe_term = parsed

    def run_solver(*terms: z3.ExprRef) -> tuple[z3.Solver, z3.CheckSatResult]:
        solver = solver_factory()
        solver.set("random_seed", RANDOM_SEED)
        solver.set("timeout", timeout_ms)
        solver.add(*terms)
        return solver, solver.check()

    evidence.update(
        {
            "variables": {name: variables[name] for name in env},
            "guards": guards,
            "unsafe": unsafe,
            "semantics": SEMANTICS,
            "timeout_ms": timeout_ms,
            "random_seed": RANDOM_SEED,
            "z3_version": z3.get_version_string(),
        }
    )
    guard_list = [term for term, _ in guard_terms]
    # Vacuity first: guards that admit no state, or an unsafe state no state can
    # satisfy, would make the combined query UNSAT for the wrong reason.
    problem = _check_vacuity(guard_list, unsafe_term, run_solver, evidence, invalid)
    if problem is not None:
        return problem

    return _interlock_verdict(guard_list, unsafe_term, run_solver, env, evidence, invalid)


def check_interlock(
    *,
    variables: object,
    guards: object,
    unsafe: object,
    timeout_ms: object,
) -> OracleResult:
    """Prove the guards exclude the unsafe state, or produce a counterexample.

    Args (keyword-only, required):
        variables: ``{name: "bool" | "int" | "real"}``.
        guards: list of Boolean expressions that always hold.
        unsafe: one Boolean expression describing the forbidden state.
        timeout_ms: positive solver budget in milliseconds.

    Returns ``PASS`` (unsat), ``FAIL`` (sat, model in ``value``/``evidence``)
    or ``INDETERMINATE`` (unknown, vacuous guards/unsafe, or a malformed
    declaration). Never raises.
    """
    return run_check(INTERLOCK_CHECK_ID, _check, variables, guards, unsafe, timeout_ms, z3.Solver)
