"""Control barrier function condition on a box, decided by Z3 (real arithmetic).

For ``x' = f(x) + g(x) u(x)`` and a barrier ``h`` the CBF condition is
``L_f h + L_g h * u + alpha * h >= 0`` wherever ``h >= 0``. This check asks Z3
for a state in the box with ``h(x) >= 0`` and the condition violated:

* ``sat``     -> ``FAIL``; the model is re-evaluated numerically (floats) and
  both inequalities must hold there, else ``INDETERMINATE``.
* ``unsat``   -> ``PASS`` (no violating state in the box).
* ``unknown`` / timeout / bad input -> ``INDETERMINATE``. Never raises.

Polynomials are lists of ``[coefficient, [e_1, ..., e_n]]`` terms (``n`` =
number of states = ``len(box)``); coefficients are finite ``int``/``float``
(never ``bool``), exponents non-negative ``int``. ``f`` and ``g`` are lists of
``n`` polynomials (single input, ``u`` a polynomial). ``box`` is ``n`` pairs
``[lo, hi]`` with ``lo <= hi``; ``alpha > 0`` and ``timeout_ms`` are required.
Floats become exact rationals, so a verdict is about the numbers as given.
Only the closed box is searched: nothing outside it is claimed.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from fractions import Fraction

import z3

from c5t.verification.packs.common import OracleResult, Status, run_check

from ._inputs import as_number, safe_repr

__all__ = ["CBF_CHECK_ID", "check_cbf"]

#: Dotted check id this module reports under.
CBF_CHECK_ID = "control.cbf"
RANDOM_SEED = 0

Poly = dict[tuple[int, ...], Fraction]


class _Invalid(ValueError):
    pass


def _term_exponents(term, n, where):
    exps = term[1]
    if (
        not isinstance(exps, (list, tuple))
        or len(exps) != n
        or any(isinstance(e, bool) or not isinstance(e, int) or e < 0 for e in exps)
    ):
        raise _Invalid(f"{where}: exponents must be {n} non-negative ints")
    return exps


def _poly(value: object, n: int, path: str) -> Poly:
    if not isinstance(value, (list, tuple)) or not value:
        raise _Invalid(f"{path}: polynomial must be a non-empty list of [coef, exponents] terms")
    poly: Poly = {}
    for i, term in enumerate(value):
        where = f"{path}[{i}]"
        if not isinstance(term, (list, tuple)) or len(term) != 2:
            raise _Invalid(f"{where}: term must be [coef, exponents]")
        coef, error = as_number(term[0], where)
        if coef is None:
            raise _Invalid(f"{where}: {error['error']}")  # type: ignore[index]
        exps = _term_exponents(term, n, where)
        key = tuple(exps)
        poly[key] = poly.get(key, Fraction(0)) + Fraction(coef)
    return poly


def _add(a: Poly, b: Poly) -> Poly:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, Fraction(0)) + v
    return out


def _mul(a: Poly, b: Poly) -> Poly:
    out: Poly = {}
    for ka, va in a.items():
        for kb, vb in b.items():
            k = tuple(x + y for x, y in zip(ka, kb, strict=True))
            out[k] = out.get(k, Fraction(0)) + va * vb
    return out


def _diff(a: Poly, i: int) -> Poly:
    out: Poly = {}
    for k, v in a.items():
        if k[i]:
            nk = (*k[:i], k[i] - 1, *k[i + 1 :])
            out[nk] = out.get(nk, Fraction(0)) + v * k[i]
    return out


def _scale(a: Poly, c: Fraction) -> Poly:
    return {k: v * c for k, v in a.items()}


def _eval_float(a: Poly, point: list[float]) -> float:
    total = 0.0
    for k, v in a.items():
        term = float(v)
        for x, e in zip(point, k, strict=True):
            term *= x**e
        total += term
    return total


def _z3_expr(a: Poly, xs: list[z3.ArithRef]) -> z3.ArithRef:
    terms = []
    for k, v in sorted(a.items()):
        term = z3.RealVal(v)
        for x, e in zip(xs, k, strict=True):
            for _ in range(e):
                term = term * x
        terms.append(term)
    return z3.Sum(*terms) if terms else z3.RealVal(0)


def _jsonable(a: Poly) -> list[list[object]]:
    return [[str(v), list(k)] for k, v in sorted(a.items())]


def _model_float(value: z3.ExprRef) -> float:
    if z3.is_rational_value(value):
        return float(value.as_fraction())
    return float(value.approx(20).as_fraction())  # algebraic number


def _box_bounds(box, evidence, bad):
    bounds: list[tuple[Fraction, Fraction]] = []
    for i, pair in enumerate(box):
        ok = isinstance(pair, (list, tuple)) and len(pair) == 2
        lo, hi = (
            (as_number(pair[0], "box")[0], as_number(pair[1], "box")[0]) if ok else (None, None)
        )
        if lo is None or hi is None or lo > hi:
            evidence["box_repr"] = safe_repr(box)
            return bad(f"box[{i}] must be finite [lo, hi] with lo <= hi")
        bounds.append((Fraction(lo), Fraction(hi)))
    return bounds


def _barrier_polynomials(f, g, n, h, u, evidence, bad):
    try:
        if not isinstance(f, (list, tuple)) or len(f) != n:
            raise _Invalid(f"f must be a list of {n} polynomials")
        if not isinstance(g, (list, tuple)) or len(g) != n:
            raise _Invalid(f"g must be a list of {n} polynomials")
        fs = [_poly(p, n, f"f[{i}]") for i, p in enumerate(f)]
        gs = [_poly(p, n, f"g[{i}]") for i, p in enumerate(g)]
        hp = _poly(h, n, "h")
        up = _poly(u, n, "u")
    except _Invalid as exc:
        evidence["error"] = str(exc)
        return bad(f"invalid input: {exc}")
    return fs, gs, hp, up


def _barrier_condition(n, hp, fs, gs, up, alpha_value):
    lfh: Poly = {}
    lgh: Poly = {}
    for i in range(n):
        dh = _diff(hp, i)
        lfh = _add(lfh, _mul(dh, fs[i]))
        lgh = _add(lgh, _mul(dh, gs[i]))
    cond = _add(_add(lfh, _mul(lgh, up)), _scale(hp, Fraction(alpha_value)))
    return cond


def _solve_barrier(n, solver_factory, timeout_ms, bounds, hp, cond):
    xs = [z3.Real(f"x{i}") for i in range(n)]
    solver = (solver_factory or z3.Solver)()
    solver.set("random_seed", RANDOM_SEED)
    solver.set("timeout", timeout_ms)
    for x, (lo, hi) in zip(xs, bounds, strict=True):
        solver.add(x >= z3.RealVal(lo), x <= z3.RealVal(hi))
    solver.add(_z3_expr(hp, xs) >= 0, _z3_expr(cond, xs) < 0)
    answer = solver.check()
    return xs, solver, answer


def _barrier_counterexample(solver, xs, hp, cond, evidence, bad):
    model = solver.model()
    point = [_model_float(model.eval(x, model_completion=True)) for x in xs]
    h_value = _eval_float(hp, point)
    cond_value = _eval_float(cond, point)
    evidence["counterexample"] = {"x": point, "h": h_value, "condition": cond_value}
    if not (math.isfinite(h_value) and math.isfinite(cond_value) and h_value >= 0 > cond_value):
        return bad("counterexample not confirmed by numeric re-evaluation")
    return OracleResult(
        check=CBF_CHECK_ID,
        status=Status.FAIL,
        value=cond_value,
        unit="L_f h + L_g h u + alpha h",
        evidence=evidence,
        reason="CBF condition violated inside {h >= 0}; see the counterexample",
    )


def _barrier_parameters(timeout_ms, alpha, box, evidence, bad):
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or timeout_ms <= 0:
        evidence["timeout_ms_repr"] = safe_repr(timeout_ms)
        return bad("invalid timeout_ms: expected a positive int")
    alpha_value, _ = as_number(alpha, "alpha")
    if alpha_value is None or not alpha_value > 0.0:
        evidence["alpha_repr"] = safe_repr(alpha)
        return bad("invalid alpha: expected a finite number > 0")
    if not isinstance(box, (list, tuple)) or not box:
        evidence["box_repr"] = safe_repr(box)
        return bad("box must be a non-empty list of [lo, hi] pairs")
    return alpha_value


def _check(f, g, h, u, alpha, box, timeout_ms, solver_factory=None) -> OracleResult:
    evidence: dict[str, object] = {}

    def result(status: Status, reason: str | None = None) -> OracleResult:
        return OracleResult(check=CBF_CHECK_ID, status=status, evidence=evidence, reason=reason)

    def bad(reason: str) -> OracleResult:
        return result(Status.INDETERMINATE, reason)

    parsed = _barrier_parameters(timeout_ms, alpha, box, evidence, bad)
    if isinstance(parsed, OracleResult):
        return parsed
    alpha_value = parsed
    n = len(box)
    parsed = _box_bounds(box, evidence, bad)
    if isinstance(parsed, OracleResult):
        return parsed
    bounds = parsed
    parsed = _barrier_polynomials(f, g, n, h, u, evidence, bad)
    if isinstance(parsed, OracleResult):
        return parsed
    fs, gs, hp, up = parsed

    # condition = L_f h + (L_g h) * u + alpha * h
    cond = _barrier_condition(n, hp, fs, gs, up, alpha_value)

    xs, solver, answer = _solve_barrier(n, solver_factory, timeout_ms, bounds, hp, cond)
    evidence.update(
        {
            "box": [[str(lo), str(hi)] for lo, hi in bounds],
            "alpha": str(Fraction(alpha_value)),
            "h": _jsonable(hp),
            "condition": _jsonable({k: v for k, v in cond.items() if v}),
            "semantics": "real_arithmetic",
            "timeout_ms": timeout_ms,
            "random_seed": RANDOM_SEED,
            "z3_version": z3.get_version_string(),
            "solver_result": str(answer),
        }
    )
    if answer == z3.unsat:
        return result(Status.PASS)
    if answer != z3.sat:
        evidence["reason_unknown"] = solver.reason_unknown()
        return bad(f"solver returned unknown: {solver.reason_unknown()}")

    return _barrier_counterexample(solver, xs, hp, cond, evidence, bad)


def check_cbf(
    f: object,
    g: object,
    h: object,
    u: object,
    alpha: object,
    box: object,
    *,
    timeout_ms: object,
    solver_factory: Callable[[], object] | None = None,
) -> OracleResult:
    """Decide whether ``L_f h + L_g h u + alpha h >= 0`` on ``{h >= 0}`` within ``box``.

    All arguments are required (see the module docstring for the polynomial
    format). Returns ``PASS`` (unsat), ``FAIL`` (sat, numerically confirmed
    counterexample in evidence) or ``INDETERMINATE`` (unknown/timeout or invalid
    input). Never raises.
    """
    return run_check(CBF_CHECK_ID, _check, f, g, h, u, alpha, box, timeout_ms, solver_factory)
