"""The symbol -> unit table: one row per symbol, validated before use.

Every pack that reads a formula eventually needs to know what ``P`` is measured
in. The table is the shared answer, so a symbol has exactly one unit across
``phys``, ``control`` and ``paper``; if two packs could define ``P``
differently, a dimensional check would prove nothing.

Shape (``schema`` = :data:`SYMBOL_TABLE_SCHEMA`):::

    {"schema": "c5t.verification.loop.symbols/1",
     "symbols": {
        "rho": {"unit": "kg/m^3", "domain": [0.5, 2.0],
                "assumptions": ["positive"], "description": "air density"},
        "v": {"unit": "m/s"}}}

Rules, each refused by name:

* every symbol has a non-empty ``unit`` string; a symbol with no unit is one
  whose checks cannot be dimensional, so it is refused at the boundary. The
  string is NOT parsed here: Pint validation belongs to the consumer (phys,
  control or paper), which owns the unit registry;
* a symbol appears once — the mapping form cannot express a duplicate, the row
  form (``symbols.toml``) can, and :func:`validate_symbol_rows` refuses it;
* ``domain`` and ``assumptions`` are optional and, when present, obey the same
  vocabulary and consistency rules :mod:`c5t.verification.packs.common.equation_spec` already
  enforces (this module imports them rather than restating them, so the two
  cannot drift);
* ``description`` is optional: a table of just units is a valid table.

:func:`check_symbol_table` returns the shared
:class:`~c5t.verification.packs.common.contract.OracleResult` instead of raising for invalid
data, exactly like :func:`~c5t.verification.packs.common.kat.check_kat_manifest`. Nothing here
writes a file.
"""

from __future__ import annotations

import keyword
import math
from collections.abc import Mapping

from .contract import OracleResult, Status
from .equation_spec import _IDENT, ASSUMPTIONS, MAX_IDENT, _assumption_domain_errors
from .units import UnitError, parse_unit

__all__ = [
    "SYMBOL_TABLE_SCHEMA",
    "check_symbol_table",
    "validate_symbol_entry",
    "validate_symbol_rows",
    "validate_symbol_table",
]

#: Schema id a symbol table declares in its ``schema`` key.
SYMBOL_TABLE_SCHEMA = "c5t.verification.loop.symbols/1"

_TABLE_KEYS = frozenset({"schema", "symbols"})
_ENTRY_OPTIONAL = frozenset({"description", "domain", "assumptions"})


def _key_errors(obj: Mapping, required: set[str], optional: set[str], where: str) -> list[str]:
    """Missing and unknown keys, named one per error."""
    errors = [f"{where}: missing key {key!r}" for key in sorted(required - set(obj))]
    extra = sorted(str(key) for key in set(obj) - required - optional)
    errors += [f"{where}: unknown key {key!r}" for key in extra]
    return errors


def _finite(value: object) -> bool:
    """A real finite number; ``bool`` is not one."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _domain_errors(domain: object, where: str) -> tuple[list[str], bool]:
    """Validate an optional closed domain; return ``(errors, parsed_ok)``."""
    if domain is None:
        return [], False
    ok = (
        isinstance(domain, list)
        and len(domain) == 2
        and all(_finite(value) for value in domain)
        and domain[0] < domain[1]
    )
    if ok:
        return [], True
    return [f"{where}: domain must be [lo, hi], two finite numbers with lo < hi"], False


def _check_symbol_name(ident, where, errors):
    if (
        not ident.strip()
        or len(ident) > MAX_IDENT
        or not _IDENT.fullmatch(ident)
        or keyword.iskeyword(ident)
    ):
        errors.append(
            f"{where}: symbol must match {_IDENT.pattern}, <= {MAX_IDENT} characters, "
            "and not be a keyword"
        )


def _check_symbol_metadata(entry, where, errors):
    unit = entry.get("unit")
    if "unit" in entry and (not isinstance(unit, str) or not unit.strip()):
        errors.append(f"{where}: unit must be a non-empty str")
    elif isinstance(unit, str) and unit.strip():
        try:
            parse_unit(unit)
        except UnitError as exc:
            errors.append(f"{where}.unit: {exc}")

    description = entry.get("description")
    if "description" in entry and (not isinstance(description, str) or not description.strip()):
        errors.append(f"{where}: description must be a non-empty str")


def _check_symbol_assumptions(entry, domain_ok, where, errors):
    if "assumptions" in entry:
        assumptions = entry["assumptions"]
        if not isinstance(assumptions, list) or not all(
            isinstance(item, str) for item in assumptions
        ):
            errors.append(f"{where}: assumptions must be a list of str")
        else:
            unknown = sorted(set(assumptions) - ASSUMPTIONS)
            if unknown:
                errors.append(f"{where}: unknown assumption(s) {', '.join(unknown)}")
            elif domain_ok:
                # Only cross-check a domain that already parsed, so one bad
                # domain is reported once instead of cascading.
                errors += _assumption_domain_errors(entry["domain"], assumptions, where)


def validate_symbol_entry(ident: object, entry: object, where: str | None = None) -> list[str]:
    """Errors for one ``symbol -> {unit, ...}`` row; empty when valid."""
    where = where or f"symbols[{ident!r}]"
    if not isinstance(ident, str):
        return [f"{where}: symbol must be a str"]
    errors: list[str] = []
    _check_symbol_name(ident, where, errors)
    if not isinstance(entry, Mapping):
        return [*errors, f"{where}: must be an object"]

    errors += _key_errors(entry, {"unit"}, set(_ENTRY_OPTIONAL), where)

    _check_symbol_metadata(entry, where, errors)
    domain_errors, domain_ok = _domain_errors(entry.get("domain"), where)
    errors += domain_errors

    _check_symbol_assumptions(entry, domain_ok, where, errors)
    return errors


def validate_symbol_table(table: object) -> list[str]:
    """Errors for ``{"schema": ..., "symbols": {...}}``; empty when valid.

    The canonical form is the one with a ``schema`` key. A bare
    ``{symbol: entry}`` mapping is also accepted: a caller assembling the table
    has no schema to declare yet, and in that form a duplicate symbol is not
    expressible, so only the row form needs the duplicate check.
    """
    if not isinstance(table, Mapping):
        return [f"table must be an object, got {type(table).__name__}"]

    if "schema" in table:
        errors = _key_errors(table, set(_TABLE_KEYS), set(), "table")
        if "schema" in table and table["schema"] != SYMBOL_TABLE_SCHEMA:
            errors.append(f"table: schema must be {SYMBOL_TABLE_SCHEMA!r}")
        if "symbols" not in table:
            return [*errors, "table: missing key 'symbols'"]
        rows = table["symbols"]
        if not isinstance(rows, Mapping):
            return [*errors, "table.symbols must be an object"]
        if not rows:
            return [*errors, "table.symbols must not be empty"]
    else:
        errors = []
        rows = table

    for ident, entry in rows.items():
        errors += validate_symbol_entry(ident, entry)
    return errors


def validate_symbol_rows(rows: object) -> list[str]:
    """Errors for the row-list form, including duplicate symbols.

    ``symbols.toml`` is a list of rows and a list is the only shape that can
    carry the same symbol twice. A second ``rho`` would make every dimensional
    check ambiguous, so it is refused here, by name.
    """
    if not isinstance(rows, (list, tuple)):
        return [f"rows must be a list, got {type(rows).__name__}"]
    if not rows:
        return ["rows must not be empty"]

    errors: list[str] = []
    seen: dict[str, int] = {}
    for index, row in enumerate(rows):
        where = f"row[{index}]"
        if not isinstance(row, Mapping):
            errors.append(f"{where}: must be an object")
            continue
        errors += _key_errors(row, {"symbol", "unit"}, set(_ENTRY_OPTIONAL), where)
        ident = row.get("symbol")
        if not isinstance(ident, str) or not ident.strip():
            errors.append(f"{where}.symbol must be a non-empty str")
            continue
        if ident in seen:
            errors.append(f"{where}: duplicate symbol {ident!r} (first at row[{seen[ident]}])")
            continue
        seen[ident] = index
        entry = {key: value for key, value in row.items() if key != "symbol"}
        errors += validate_symbol_entry(ident, entry, f"{where}: {ident!r}")
    return errors


def check_symbol_table(table: object) -> OracleResult:
    """The table as a verdict: ``PASS``, or ``FAIL`` with every error named."""
    errors = validate_symbol_table(table)
    if errors:
        return OracleResult(
            check="symbols.table",
            status=Status.FAIL,
            evidence={"errors": errors, "error_count": len(errors)},
            reason="invalid symbol table: " + "; ".join(errors),
        )
    symbols = table["symbols"] if "schema" in table else table
    return OracleResult(
        check="symbols.table",
        status=Status.PASS,
        evidence={"symbols": sorted(symbols), "count": len(symbols)},
    )
