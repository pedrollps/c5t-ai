"""Equations: LaTeX in, a canonical SymPy form out, with its symbols and units.

The chain in this module is deliberately narrow, and each step refuses rather
than guesses:

1. **Parse.** ``latex2sympy2`` turns LaTeX into a SymPy expression. Its failure
   modes are handled here once (it raises bare ``Exception`` and prints version
   chatter to stdout), so callers see :class:`EquationError` and a clean stream.
2. **Canonicalise.** ``sympy.srepr`` is the canonical form that is stored and
   compared. ``sympy.latex`` is kept too, but as *display*: re-rendering is not a
   comparison, so the two are never confused. Nothing is ever ``eval``'d: this
   package calls no ``sympify``, ``parse_expr``, ``eval`` or ``exec`` on any CLI
   or symbol-table string (``test_determinism`` scans the sources for them). Symbol
   names are compared as strings. ``latex2sympy2`` itself only reaches
   ``parse_expr`` through its ``VARIABLE_VALUES`` registry, which is populated
   solely by its ``set_variances``/``var`` API; nothing here calls that API, so
   the registry stays empty and the parse path is the ANTLR grammar alone.
3. **Declare.** Every free symbol must have a row in the paper's symbol table.
   An undeclared symbol is an error, not an implicit dimensionless quantity: a
   symbol without a unit is a claim nobody made.
4. **Check units.** Pint parses each row's unit string and reports its
   dimensionality (a consistency check, never a proof of the equation). Offset
   units are refused: ``degC`` and ``degF`` have no meaningful zero point, so a
   product or ratio of them is ambiguous, and a table that stores one would be
   storing a unit the equation cannot use.

Two of ``latex2sympy2``'s behaviours shape the code below, and both were found by
probing the library rather than assumed:

* it returns **only the right-hand side** of ``A = B`` (``F = ma`` parses to
  ``m*a``). Silently dropping the left side would let an equation's subject go
  undeclared, so the source is split on a single top-level ``=`` and each side is
  parsed; the equation is rebuilt as ``Eq(lhs, rhs, evaluate=False)``.
* a bare ``E`` is a parse error (it lexes as exponent notation), while ``e`` is
  Euler's number. That is the library's grammar, not a choice here; an equation
  using ``E`` therefore fails loudly with the parser's message instead of
  quietly meaning something else.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
import json
import platform

import sympy

from c5t.verification.packs.common.units import ureg

with contextlib.redirect_stdout(io.StringIO()):
    # ``latex2sympy2`` builds its ANTLR recognisers at import time, and each one
    # prints a "runtime and generated code versions disagree" line to stdout
    # before anything is parsed. That is expected (see the ANTLR override note in
    # the root pyproject) but it is not ours to print: this module's stdout is
    # the CLI's report. The redirect is scoped to the import and reapplied around
    # every parse below.
    import latex2sympy2

from . import sources

__all__ = [
    "REQUIRED_RECEIPT_KEYS",
    "EquationError",
    "EquationForm",
    "SymbolTable",
    "canonical_sha256",
    "canonicalise",
    "equation_id",
    "receipt_payload",
    "sha256_bytes",
    "sha256_json",
    "symbol_table_hash",
    "tool_versions",
    "validate_units",
]


class EquationError(ValueError):
    """An equation, a symbol table or a receipt is not acceptable."""


#: Registry for unit parsing. Module-level because constructing one is not free
#: and the definitions are static; nothing here mutates it.
_UREG = ureg

#: Keys a receipt must carry. A receipt missing one is not a receipt: the point
#: of the list is that verification can name what is absent.
REQUIRED_RECEIPT_KEYS = (
    "equation_id",
    "approver",
    "approved_at",
    "decision",
    "pdf_sha256",
    "page",
    "png_sha256",
    "latex",
    "latex_sha256",
    "sympy_srepr",
    "sympy_srepr_sha256",
    "symbols_sha256",
    "tool_versions",
)

#: Distributions whose versions are recorded in every receipt: the renderer that
#: produced the PNG, and the parser and CAS that produced the canonical form.
_TOOL_DISTRIBUTIONS = ("latex2sympy2", "pypdfium2", "sympy")


def sha256_bytes(raw: bytes) -> str:
    """SHA-256 of ``raw``, lowercase hex."""
    return sources.sha256_bytes(raw)


def sha256_json(payload: object) -> str:
    """Digest of a canonical JSON encoding of ``payload``.

    Canonical means: keys sorted, no insignificant whitespace, UTF-8, and
    ``ensure_ascii=False`` so a description in Portuguese hashes as text rather
    than as escapes. The same payload must produce the same digest on any
    machine, which is why the encoding is spelled out here instead of left to
    ``json.dumps`` defaults.
    """
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_bytes(text.encode("utf-8"))


def canonical_sha256(srepr: str) -> str:
    """Digest of the canonical form's UTF-8 text: the hash the approver confirms."""
    return sha256_bytes(srepr.encode("utf-8"))


def _distribution_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"


def tool_versions() -> dict[str, str]:
    """Versions of the tools that produced a receipt's render and canonical form.

    Recorded, not verified: a later upgrade is not tampering, and the
    ``canonical`` re-parse is what detects a parser whose output drifted.
    """
    versions = {name: _distribution_version(name) for name in _TOOL_DISTRIBUTIONS}
    versions["python"] = platform.python_version()
    return dict(sorted(versions.items()))


class EquationForm:
    """One equation reduced to its stored form.

    Attributes:
        latex: The LaTeX as the human typed it.
        srepr: ``sympy.srepr`` of the canonical expression — the stored form.
        sympy_latex: ``sympy.latex`` of the same expression, for display.
        free_symbols: Every free symbol's name, sorted.
    """

    __slots__ = ("expression", "free_symbols", "latex", "srepr", "sympy_latex")

    def __init__(self, latex: str, expression: sympy.Expr) -> None:
        self.expression = expression
        self.latex = latex
        self.srepr = sympy.srepr(expression)
        self.sympy_latex = sympy.latex(expression)
        self.free_symbols = tuple(sorted(str(symbol) for symbol in expression.free_symbols))

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"EquationForm(srepr={self.srepr!r})"


class SymbolTable:
    """A paper's ``symbols.toml``: one row per symbol, with a checked unit.

    Attributes:
        entries: ``(name, unit_string, description)`` in file order.
        dimensions: ``name -> Pint dimensionality string``, computed once.
        specs: ``name -> {ident, domain, assumptions}`` for rows that declare them
            (validated by the loader; used by ``export-spec``).
    """

    __slots__ = ("dimensions", "entries", "specs")

    def __init__(
        self,
        entries: list[tuple[str, str, str]],
        specs: dict[str, dict[str, object]] | None = None,
    ) -> None:
        self.specs = specs or {}
        if not entries:
            raise EquationError("a symbol table needs at least one [[symbol]]")
        seen: set[str] = set()
        dimensions: dict[str, str] = {}
        for name, unit, _description in entries:
            if name in seen:
                raise EquationError(f"symbol {name!r} appears twice in the symbol table")
            seen.add(name)
            dimensions[name] = validate_units(name, unit)
        self.entries = tuple(entries)
        self.dimensions = dimensions

    def names(self) -> tuple[str, ...]:
        """Every declared symbol name, in file order."""
        return tuple(name for name, _unit, _description in self.entries)

    def unit_of(self, name: str) -> str:
        """The unit string declared for ``name``."""
        for entry_name, unit, _description in self.entries:
            if entry_name == name:
                return unit
        raise EquationError(f"symbol {name!r} is not in the table")

    def pairs(self) -> tuple[tuple[str, str], ...]:
        """``(name, unit)`` pairs, in file order — what the ledger stores."""
        return tuple((name, unit) for name, unit, _description in self.entries)

    def to_toml_text(self) -> str:
        """Render the table as a standalone ``symbols.toml`` document.

        The bytes are what gets hashed into the approval receipt, so the header
        is part of the format rather than a comment someone might drop.
        """
        lines = [
            "# c5t-paper symbol table. One [[symbol]] per free symbol in the equation.",
            "# The unit string is validated with Pint; offset units (degC, degF) are refused.",
            "",
        ]
        for name, unit, description in self.entries:
            lines.append("[[symbol]]")
            lines.append(f"name = {sources.toml_string(name)}")
            lines.append(f"unit = {sources.toml_string(unit)}")
            lines.append(f"description = {sources.toml_string(description)}")
            lines.append("")
        return chr(10).join(lines)

    def check_declares(self, free_symbols: tuple[str, ...]) -> None:
        """Refuse a free symbol that has no row in the table.

        The direction is one-way on purpose: the table belongs to the *source*,
        not to one equation, so a paper with two equations legitimately carries a
        row used by the other one. What may never happen is the opposite — an
        equation using a symbol nobody declared — because that symbol would have
        no unit and no agreed meaning, and approving the equation would be
        approving a claim about a quantity the table does not describe.
        """
        declared = set(self.names())
        missing = sorted(set(free_symbols) - declared)
        if missing:
            raise EquationError(
                "equation uses symbol(s) with no row in the symbol table: " + ", ".join(missing)
            )


def validate_units(name: str, unit: str) -> str:
    """Validate one unit string with Pint and return its dimensionality.

    Args:
        name: The symbol the unit belongs to, for the error message.
        unit: A Pint unit expression, e.g. ``"kg/m^3"`` or ``"1/s"``.

    Returns:
        Pint's dimensionality string, e.g. ``"[length] / [time] ** 2"``.

    Raises:
        EquationError: The string is not a unit Pint knows, or it is an offset
            unit (``degC``/``degF``/``dB``): those have no multiplicative zero,
            so any product or ratio of them is ambiguous and a table that stores
            one is storing a unit the equation cannot use.
    """
    if not isinstance(unit, str) or not unit.strip():
        raise EquationError(f"symbol {name!r} has an empty unit")
    try:
        parsed = _UREG.Unit(unit)
    except Exception as exc:  # Pint raises several unrelated types
        raise EquationError(
            f"symbol {name!r}: {unit!r} is not a unit Pint can parse: {exc}"
        ) from exc

    # Pint tracks whether a unit is multiplicative: ``degC`` and ``degF`` are not,
    # because ``0 degC`` is 273.15 K rather than an origin. That flag is the
    # registry's own statement, so it is the test — a hand-maintained list of
    # offset names would drift the moment the registry learned a new one.
    #
    # A zero conversion is *not* a usable test: ``0 degC`` converts happily, and
    # only arithmetic (``2 * 1 degC``) raises. The flag is checked instead of
    # provoking that error, so the refusal carries a message about the unit
    # rather than Pint's generic "ambiguous operation".
    if not _UREG.Quantity(1.0, parsed)._is_multiplicative:
        raise EquationError(
            f"symbol {name!r}: {unit!r} is an offset unit; use a multiplicative unit "
            "(e.g. kelvin instead of degC)"
        )
    return str(parsed.dimensionality)


def _parse(tex: str) -> sympy.Expr:
    """Parse one LaTeX expression with ``latex2sympy2``, quietly.

    The library prints an ANTLR version line to stdout on every parse and raises
    a bare ``Exception`` on bad input. Both are absorbed here so the CLI's output
    stays machine-readable and callers catch one type.
    """
    if not isinstance(tex, str) or not tex.strip():
        raise EquationError("LaTeX is empty")
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            parsed = latex2sympy2.latex2sympy(tex)
    except Exception as exc:
        first = str(exc).splitlines()[0] if str(exc) else "parse failed"
        raise EquationError(f"cannot parse LaTeX {tex!r}: {first}") from exc
    if not isinstance(parsed, sympy.Expr):
        raise EquationError(
            f"LaTeX {tex!r} did not parse to a single expression, got {type(parsed).__name__}"
        )
    return parsed


def _relation_positions(tex: str) -> list[int]:
    """Every index of a top-level ``=`` that could be the relation.

    Braces, parentheses and brackets are tracked, so an ``=`` inside a subscript
    or a group is not a relation, and ``==``/``<=``/``>=``/``!=``/``:=`` never
    match because the neighbouring character is checked too.

    Returning *every* position — rather than "the one, or ``None`` if there are
    two" — is what lets :func:`canonicalise` refuse ``a = b = c`` as an error
    instead of handing it to a parser that keeps only the last term. Silently
    reducing a chained relation to its final symbol is the same class of bug as
    losing the left-hand side of a simple one, so both are refused by name.
    """
    positions: list[int] = []
    depth = 0
    index = 0
    while index < len(tex):
        char = tex[index]
        if char in "{([":
            depth += 1
        elif char in "})]":
            depth = max(0, depth - 1)
        elif char == "=" and depth == 0:
            following = tex[index + 1 : index + 2]
            preceding = tex[index - 1] if index > 0 else ""
            if following != "=" and preceding not in ("<", ">", "!", "=", ":"):
                positions.append(index)
        index += 1
    return positions


def canonicalise(latex: str) -> EquationForm:
    """Turn LaTeX into the canonical stored form.

    A relation (``lhs = rhs``) is split at its single top-level ``=`` and each
    side is parsed, because ``latex2sympy2`` keeps only the right-hand side: an
    ``F = ma`` parsed in one call would silently lose ``F`` and then pass a
    symbol-table check that never saw it. An expression with no relation is
    parsed whole.

    Args:
        latex: The LaTeX exactly as the human typed it.

    Returns:
        An :class:`EquationForm` with the canonical ``srepr`` and the display
        LaTeX.

    Raises:
        EquationError: The LaTeX is empty, has more than one relation, or either
            side fails to parse.
    """
    if not isinstance(latex, str) or not latex.strip():
        raise EquationError("LaTeX is empty")

    positions = _relation_positions(latex)
    if not positions:
        expression = _parse(latex)
    elif len(positions) > 1:
        raise EquationError(
            f"LaTeX {latex!r} has {len(positions)} top-level '=': exactly one relation is "
            "supported, because a chained relation parsed as one expression would keep "
            "only its last term"
        )
    else:
        split = positions[0]
        left_tex, right_tex = latex[:split], latex[split + 1 :]
        if not left_tex.strip() or not right_tex.strip():
            raise EquationError(f"LaTeX {latex!r} has a relation with an empty side")
        left = _parse(left_tex)
        right = _parse(right_tex)
        expression = sympy.Eq(left, right, evaluate=False)

    return EquationForm(latex, expression)


def equation_id(source_id: str, label: str) -> str:
    """The locked id of one equation: ``<source>#<label>``."""
    if not isinstance(source_id, str) or not source_id.strip():
        raise EquationError("source id is empty")
    if not isinstance(label, str) or not label.strip():
        raise EquationError("equation label is empty")
    return f"{source_id}#{label}"


def symbol_table_hash(raw: bytes) -> str:
    """Digest of the exact ``symbols.toml`` bytes that were approved.

    Bytes, not text: a file written with CRLF and the same file re-read as text
    and re-encoded as LF are two artifacts, and the approval is of the one on
    disk. Hashing the decoded text would make the digest depend on the reader's
    newline policy instead of on what was signed.
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise EquationError(f"symbol table hash needs bytes, got {type(raw).__name__}")
    return sha256_bytes(bytes(raw))


def receipt_payload(
    *,
    equation: str,
    approver: str,
    approved_at: str,
    pdf_sha256: str,
    page: int,
    png_sha256: str,
    latex: str,
    sympy_srepr: str,
    symbols_sha256: str,
    crop: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build the canonical receipt body.

    One function builds it and one verifies it, so the set of keys a receipt
    carries cannot drift between writing and checking. ``decision`` and
    ``version`` are set here rather than by the caller: a receipt whose decision
    was a parameter could be written as anything. The two text digests are
    derived here for the same reason: ``sympy_srepr_sha256`` is the hash whose
    prefix the approver typed, and it is computed by the same function.

    ``crop`` (v0.2b, optional) carries ``crop_bbox``, ``crop_scale`` and
    ``crop_sha256``; a receipt without it is a whole-page approval.
    """
    return (crop or {}) | {
        "version": 1,
        "decision": "approved",
        "equation_id": equation,
        "approver": approver,
        "approved_at": approved_at,
        "pdf_sha256": pdf_sha256,
        "page": page,
        "png_sha256": png_sha256,
        "latex": latex,
        "latex_sha256": sha256_bytes(latex.encode("utf-8")),
        "sympy_srepr": sympy_srepr,
        "sympy_srepr_sha256": canonical_sha256(sympy_srepr),
        "symbols_sha256": symbols_sha256,
        "tool_versions": tool_versions(),
    }
