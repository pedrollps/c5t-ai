"""EquationSpec: the JSON shape a paper equation crosses into a physics check in.

Structure only. This module knows nothing about SymPy or any pack: the producer
(``c5t-paper export-spec``) and the consumer (``c5t.verification.packs.phys``) both call
:func:`validate_equation_spec`, so neither side can drift from the other's idea
of a well-formed spec. Whether ``expr`` *parses* is the consumer's question.

Shape (``schema`` = :data:`SCHEMA`)::

    {"schema": "c5t.equation/2",
     "target": "P",
     "expr": "A*rho*v**3/2",
     "symbols": {"rho": {"domain": [0.5, 2.0], "assumptions": ["positive"], "unit": "kg/m^3"}},
     "source": {"ledger_id": "pdf:betz#eq:power",
                "latex_sha256": "<64 hex>", "spec_srepr_sha256": "<64 hex>"}}

``expr`` is always the resolved right-hand side; ``target`` is the declared symbol
it defines (``P = A*rho*v**3/2``), or ``None`` for a bare expression. ``target_kind``
is reserved: optional, and ``"symbol"`` is the only value v1 accepts.
"""

from __future__ import annotations

import keyword
import math
import re

__all__ = ["ASSUMPTIONS", "SCHEMA", "TARGET_KINDS", "validate_equation_spec", "validate_symbol"]

SCHEMA = "c5t.equation/2"

#: Reserved optional key; the only accepted value in v1.
TARGET_KINDS = frozenset({"symbol"})

#: Assumption names a symbol may declare.
ASSUMPTIONS = frozenset(
    {"real", "positive", "negative", "nonnegative", "nonpositive", "nonzero", "integer"}
)

MAX_EXPR = 2000
MAX_IDENT = 64
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_TOP_KEYS = {"schema", "target", "expr", "symbols", "source"}
_SYMBOL_KEYS = {"domain", "assumptions", "unit"}
_SOURCE_KEYS = {"ledger_id", "latex_sha256", "spec_srepr_sha256"}


def _keys(obj: dict, required: set[str], optional: set[str], where: str) -> list[str]:
    errors = [f"{where}: missing key {k!r}" for k in sorted(required - set(obj))]
    extra = sorted(str(k) for k in set(obj) - required - optional)
    errors += [f"{where}: unknown key {k!r}" for k in extra]
    return errors


def _finite(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _check_sign_assumptions(names, lo, hi, where, errors):
    if "positive" in names and lo <= 0:
        errors.append(f"{where}: positive requires domain lo > 0")
    if "nonnegative" in names and lo < 0:
        errors.append(f"{where}: nonnegative requires domain lo >= 0")
    if "negative" in names and hi >= 0:
        errors.append(f"{where}: negative requires domain hi < 0")
    if "nonpositive" in names and hi > 0:
        errors.append(f"{where}: nonpositive requires domain hi <= 0")


def _assumption_domain_errors(domain: list, assumptions: list[str], where: str) -> list[str]:
    """Reject assumptions that contradict the declared closed domain."""
    lo, hi = float(domain[0]), float(domain[1])
    names = set(assumptions)
    errors: list[str] = []
    _check_sign_assumptions(names, lo, hi, where, errors)
    if "nonzero" in names and lo <= 0 <= hi:
        errors.append(f"{where}: nonzero domain must exclude 0")
    if (
        {"positive", "negative"} <= names
        or {"positive", "nonpositive"} <= names
        or {"negative", "nonnegative"} <= names
    ):
        errors.append(f"{where}: contradictory assumptions")
    if "integer" in names and math.ceil(lo) > math.floor(hi):
        errors.append(f"{where}: integer domain contains no integer")
    return errors


def _check_identifier(ident, where, errors):
    if (
        not isinstance(ident, str)
        or len(ident) > MAX_IDENT
        or not _IDENT.fullmatch(ident)
        or keyword.iskeyword(ident)
    ):
        errors.append(f"{where}: ident must match {_IDENT.pattern}, <= {MAX_IDENT}, not a keyword")


def _valid_domain(domain: object) -> bool:
    return (
        isinstance(domain, list)
        and len(domain) == 2
        and all(_finite(v) for v in domain)
        and domain[0] < domain[1]
    )


def _check_domain(spec, where, errors):
    domain = spec.get("domain")
    if "domain" in spec and not _valid_domain(domain):
        errors.append(f"{where}: domain must be [lo, hi], two finite numbers with lo < hi")
    return domain


def _check_assumptions(spec, domain, where, errors):
    assumptions = spec.get("assumptions")
    if "assumptions" in spec:
        if not isinstance(assumptions, list) or not all(isinstance(a, str) for a in assumptions):
            errors.append(f"{where}: assumptions must be a list of str")
        else:
            unknown = sorted(set(assumptions) - ASSUMPTIONS)
            if unknown:
                errors.append(f"{where}: unknown assumption(s) {', '.join(unknown)}")
            elif _valid_domain(domain):
                errors += _assumption_domain_errors(domain, assumptions, where)


def validate_symbol(ident: object, spec: object) -> list[str]:
    """Errors for one ``ident -> {domain, assumptions, unit?}`` entry; empty if valid."""
    where = f"symbols[{ident!r}]"
    errors: list[str] = []
    _check_identifier(ident, where, errors)
    if not isinstance(spec, dict):
        return [*errors, f"{where}: must be an object"]
    errors += _keys(spec, {"domain", "assumptions"}, {"unit"}, where)
    domain = _check_domain(spec, where, errors)
    _check_assumptions(spec, domain, where, errors)
    if spec.get("unit") is not None and not isinstance(spec.get("unit"), str):
        errors.append(f"{where}: unit must be a str or null")
    return errors


def _check_target_expression(obj, errors):
    if "schema" in obj and obj["schema"] != SCHEMA:
        errors.append(f"spec: schema must be {SCHEMA!r}")
    kind = obj.get("target_kind", "symbol")
    if not isinstance(kind, str) or kind not in TARGET_KINDS:
        errors.append("spec: target_kind must be 'symbol'")
    expr = obj.get("expr")
    if "expr" in obj and not (isinstance(expr, str) and expr.strip() and len(expr) <= MAX_EXPR):
        errors.append(f"spec: expr must be a non-empty str of <= {MAX_EXPR} characters")


def _check_symbols(obj, errors):
    symbols = obj.get("symbols")
    if "symbols" in obj:
        if not isinstance(symbols, dict) or not symbols:
            errors.append("spec: symbols must be a non-empty object")
        else:
            for ident, spec in symbols.items():
                errors += validate_symbol(ident, spec)
    return symbols


def _check_source(obj, errors):
    if "source" not in obj:
        return
    source = obj["source"]
    if not isinstance(source, dict):
        errors.append("spec: source must be an object")
        return
    errors += _keys(source, _SOURCE_KEYS, set(), "source")
    ledger_id = source.get("ledger_id")
    if "ledger_id" in source and not (isinstance(ledger_id, str) and ledger_id.strip()):
        errors.append("source: ledger_id must be a non-empty str")
    for key in ("latex_sha256", "spec_srepr_sha256"):
        value = source.get(key)
        if key in source and not (isinstance(value, str) and _HEX64.fullmatch(value)):
            errors.append(f"source: {key} must be 64 lowercase hex characters")


def validate_equation_spec(obj: object) -> list[str]:
    """Structural errors in ``obj`` as an EquationSpec; an empty list means valid."""
    if not isinstance(obj, dict):
        return ["spec must be a JSON object"]
    errors = _keys(obj, _TOP_KEYS, {"target_kind"}, "spec")
    _check_target_expression(obj, errors)
    symbols = _check_symbols(obj, errors)
    target = obj.get("target")
    declared = isinstance(target, str) and isinstance(symbols, dict) and target in symbols
    if "target" in obj and target is not None and not declared:
        errors.append(f"spec: target {target!r} must be null or a declared symbol")
    _check_source(obj, errors)
    return errors
