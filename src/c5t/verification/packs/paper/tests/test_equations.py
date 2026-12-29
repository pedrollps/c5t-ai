"""Equation tests: the parse, the canonical form, and the symbol/unit table.

``latex2sympy2`` has two behaviours these tests pin, because both were found by
probing rather than assumed:

* it returns only the **right-hand side** of ``A = B``. An ``F = ma`` parsed in
  one call yields ``m*a``, so the module splits at the top-level ``=`` and the
  tests below assert the left side survives.
* a bare ``E`` is a parse error in its grammar while ``e`` is Euler's number.
  That is the library's, not this repo's, and the test asserts the failure rather
  than pretending the symbol works.

Nothing here needs a PDF: the equation module is pure SymPy/Pint, and it is
tested that way so a parse failure is never confused with a PDF problem.
"""

from __future__ import annotations

import pytest

from c5t.verification.packs.paper.equations import (
    EquationError,
    SymbolTable,
    canonicalise,
    equation_id,
    receipt_payload,
    sha256_json,
    symbol_table_hash,
    validate_units,
)

POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"


class TestCanonicalise:
    def test_a_valid_latex_parses_to_a_canonical_srepr(self) -> None:
        form = canonicalise(POWER_TEX)
        assert form.srepr.startswith("Equality(")
        assert "Symbol('P')" in form.srepr
        assert "Symbol('rho')" in form.srepr

    def test_the_canonical_form_is_stable_across_calls(self) -> None:
        assert canonicalise(POWER_TEX).srepr == canonicalise(POWER_TEX).srepr

    def test_equivalent_spacing_produces_the_same_srepr(self) -> None:
        tight = canonicalise(r"P = \frac{1}{2}\rho A v^{3}")
        loose = canonicalise(r"P = \frac{1}{2} \rho A v^{3}")
        assert tight.srepr == loose.srepr

    def test_the_left_hand_side_is_not_dropped(self) -> None:
        """The reason the source is split: one call would return only ``m*a``."""
        form = canonicalise(r"F = m a")
        assert "Symbol('F')" in form.srepr
        assert form.free_symbols == ("F", "a", "m")

    def test_free_symbols_are_sorted_and_deduplicated(self) -> None:
        form = canonicalise(r"P = \rho A v^{3} + \rho A")
        assert form.free_symbols == ("A", "P", "rho", "v")

    def test_the_display_latex_is_kept_separately_from_the_srepr(self) -> None:
        form = canonicalise(POWER_TEX)
        assert form.sympy_latex != form.srepr
        assert "P" in form.sympy_latex

    def test_an_expression_without_a_relation_parses(self) -> None:
        form = canonicalise(r"\sqrt{\frac{k}{m}}")
        assert form.srepr.startswith("Pow(")
        assert form.free_symbols == ("k", "m")

    def test_an_empty_latex_is_refused(self) -> None:
        with pytest.raises(EquationError, match="empty"):
            canonicalise("")

    def test_whitespace_only_latex_is_refused(self) -> None:
        with pytest.raises(EquationError, match="empty"):
            canonicalise("   ")

    def test_malformed_latex_is_refused(self) -> None:
        with pytest.raises(EquationError, match="cannot parse"):
            canonicalise(r"\frac{1}{")

    def test_an_unknown_command_is_refused(self) -> None:
        with pytest.raises(EquationError, match="cannot parse"):
            canonicalise(r"\notarealcommand{x}")

    def test_a_relation_with_an_empty_side_is_refused(self) -> None:
        for tex in ("= m a", "F =", "F =  "):
            with pytest.raises(EquationError, match="empty side"):
                canonicalise(tex)

    def test_two_relations_are_refused_rather_than_guessed(self) -> None:
        """One call would return only ``c``; refusing is the only honest answer."""
        with pytest.raises(EquationError, match="top-level '='"):
            canonicalise(r"a = b = c")

    def test_an_equality_operator_is_not_mistaken_for_a_relation(self) -> None:
        form = canonicalise(r"x = 1")
        assert form.srepr == "Equality(Symbol('x'), Integer(1))"

    def test_an_equals_inside_a_group_is_not_treated_as_a_relation(self) -> None:
        """The split ignores a nested ``=``; the parse then fails on its own terms.

        ``latex2sympy2`` cannot parse ``x_{a=b}``, so the point here is *which*
        error comes out: the split must not turn it into an equality of ``x_{a``
        and ``b}``, which would be a silently different equation.
        """
        with pytest.raises(EquationError, match="cannot parse"):
            canonicalise(r"x_{a=b}")

    def test_a_subscript_does_not_split_the_relation(self) -> None:
        form = canonicalise(r"K_p = 2")
        assert form.free_symbols == ("K_p",)

    def test_euler_e_is_not_a_free_symbol(self) -> None:
        form = canonicalise(r"e^{x}")
        assert form.free_symbols == ("x",)

    def test_a_bare_uppercase_E_does_not_parse_and_says_so(self) -> None:
        """The library's grammar, pinned so a change in it is visible."""
        with pytest.raises(EquationError, match="cannot parse"):
            canonicalise("E = 1")

    def test_nothing_is_evaluated(self) -> None:
        """``Integral`` stays an integral: the pipeline canonicalises, never evals."""
        form = canonicalise(r"\int_0^1 x \, dx")
        assert "Integral(" in form.srepr


class TestValidateUnits:
    @pytest.mark.parametrize(
        ("unit", "dimension"),
        [
            ("m/s^2", "[length] / [time] ** 2"),
            ("kg/m^3", "[mass] / [length] ** 3"),
            ("W", "[mass] * [length] ** 2 / [time] ** 3"),
            ("m^2", "[length] ** 2"),
        ],
    )
    def test_a_valid_unit_reports_its_dimension(self, unit: str, dimension: str) -> None:
        assert validate_units("x", unit) == dimension

    @pytest.mark.parametrize("unit", ["degC", "degF"])
    def test_an_offset_unit_is_refused(self, unit: str) -> None:
        with pytest.raises(EquationError, match="offset unit"):
            validate_units("T", unit)

    def test_a_multiplicative_temperature_unit_is_accepted(self) -> None:
        assert validate_units("T", "kelvin") == "[temperature]"

    def test_a_delta_temperature_unit_is_accepted(self) -> None:
        assert validate_units("dT", "delta_degC") == "[temperature]"

    def test_an_unparsable_unit_is_refused(self) -> None:
        with pytest.raises(EquationError, match="Pint can parse"):
            validate_units("x", "bogus_unit_xyz")

    def test_an_empty_unit_is_refused(self) -> None:
        for unit in ("", "   "):
            with pytest.raises(EquationError, match="empty unit"):
                validate_units("x", unit)

    def test_a_dimensionaless_unit_is_accepted(self) -> None:
        assert validate_units("n", "dimensionless") == "dimensionless"


class TestSymbolTable:
    def _table(self) -> SymbolTable:
        return SymbolTable(
            [
                ("P", "W", "mechanical power"),
                ("rho", "kg/m^3", "air density"),
                ("A", "m^2", "disc area"),
                ("v", "m/s", "wind speed"),
            ]
        )

    def test_names_are_in_file_order(self) -> None:
        assert self._table().names() == ("P", "rho", "A", "v")

    def test_pairs_are_name_unit_in_file_order(self) -> None:
        pairs = self._table().pairs()
        assert pairs[0] == ("P", "W")
        assert pairs[3] == ("v", "m/s")

    def test_dimensions_are_recorded_per_symbol(self) -> None:
        dimensions = self._table().dimensions
        assert dimensions["P"] == "[mass] * [length] ** 2 / [time] ** 3"
        assert dimensions["A"] == "[length] ** 2"

    def test_a_duplicate_symbol_is_refused(self) -> None:
        with pytest.raises(EquationError, match="twice"):
            SymbolTable([("P", "W", "a"), ("P", "W", "b")])

    def test_an_empty_table_is_refused(self) -> None:
        with pytest.raises(EquationError, match="at least one"):
            SymbolTable([])

    def test_an_invalid_unit_fails_at_table_construction(self) -> None:
        with pytest.raises(EquationError, match="Pint can parse"):
            SymbolTable([("x", "nonsense_unit", "a")])

    def test_an_offset_unit_fails_at_table_construction(self) -> None:
        with pytest.raises(EquationError, match="offset unit"):
            SymbolTable([("T", "degC", "temperature")])

    def test_an_undeclared_symbol_is_refused(self) -> None:
        with pytest.raises(EquationError, match="no row"):
            self._table().check_declares(("P", "rho", "A", "v", "omega"))

    def test_every_declared_symbol_passes(self) -> None:
        self._table().check_declares(("P", "rho", "A", "v"))

    def test_an_unused_row_is_allowed(self) -> None:
        """The table belongs to the source, so a second equation may need its rows."""
        table = SymbolTable([("P", "W", "a"), ("m", "kg", "b"), ("v", "m/s", "c")])
        table.check_declares(("P", "m", "v"))
        table.check_declares(("m", "v"))

    def test_unit_of_returns_the_declared_string(self) -> None:
        assert self._table().unit_of("rho") == "kg/m^3"

    def test_unit_of_an_absent_symbol_raises(self) -> None:
        with pytest.raises(EquationError, match="not in the table"):
            self._table().unit_of("nope")

    def test_the_toml_text_round_trips_through_the_loader_format(self) -> None:
        import tomllib

        text = self._table().to_toml_text()
        data = tomllib.loads(text)
        assert [entry["name"] for entry in data["symbol"]] == ["P", "rho", "A", "v"]
        assert data["symbol"][1]["unit"] == "kg/m^3"

    def test_every_row_is_its_own_table_banner(self) -> None:
        """A ``[[symbol]]`` inside the header comment must not count as a row."""
        text = self._table().to_toml_text()
        table_lines = [line for line in text.splitlines() if line.strip() == "[[symbol]]"]
        assert len(table_lines) == 4

    def test_a_description_with_quotes_survives_the_toml_escaping(self) -> None:
        table = SymbolTable([("x", "m", 'a "quoted" description')])
        assert 'description = "a \\"quoted\\" description"' in table.to_toml_text()


class TestIds:
    def test_the_equation_id_is_source_hash_label(self) -> None:
        assert equation_id("pdf:betz", "eq:power") == "pdf:betz#eq:power"

    @pytest.mark.parametrize("source", ["", "  "])
    def test_an_empty_source_is_refused(self, source: str) -> None:
        with pytest.raises(EquationError, match="source id"):
            equation_id(source, "eq:a")

    @pytest.mark.parametrize("label", ["", "  "])
    def test_an_empty_label_is_refused(self, label: str) -> None:
        with pytest.raises(EquationError, match="label"):
            equation_id("pdf:1", label)


class TestHashes:
    def test_the_table_hash_is_over_the_bytes_given(self) -> None:
        assert symbol_table_hash(b"abc") == symbol_table_hash(b"abc")
        assert symbol_table_hash(b"abc") != symbol_table_hash(b"abd")

    def test_crlf_and_lf_bytes_hash_differently(self) -> None:
        assert symbol_table_hash(b"a\r\nb") != symbol_table_hash(b"a\nb")

    def test_the_table_hash_refuses_text(self) -> None:
        with pytest.raises(EquationError, match="needs bytes"):
            symbol_table_hash("abc")  # type: ignore[arg-type]

    def test_the_json_hash_is_canonical_across_key_order(self) -> None:
        assert sha256_json({"a": 1, "b": 2}) == sha256_json({"b": 2, "a": 1})

    def test_the_json_hash_keeps_unicode_as_text(self) -> None:
        assert sha256_json({"x": "ação"}) == sha256_json({"x": "ação"})
        assert sha256_json({"x": "ação"}) != sha256_json({"x": "acao"})


class TestReceiptPayload:
    def _payload(self) -> dict[str, object]:
        return receipt_payload(
            equation="pdf:1#eq:a",
            approver="Owner",
            approved_at="2026-01-01T00:00:00Z",
            pdf_sha256="a" * 64,
            page=1,
            png_sha256="b" * 64,
            latex="x = 1",
            sympy_srepr="Equality(Symbol('x'), Integer(1))",
            symbols_sha256="c" * 64,
        )

    def test_the_decision_is_approved_and_not_a_parameter(self) -> None:
        assert self._payload()["decision"] == "approved"

    def test_every_required_key_is_present(self) -> None:
        payload = self._payload()
        for key in (
            "equation_id",
            "approver",
            "approved_at",
            "pdf_sha256",
            "page",
            "png_sha256",
            "latex",
            "sympy_srepr",
            "symbols_sha256",
        ):
            assert key in payload

    def test_the_payload_carries_a_version(self) -> None:
        assert self._payload()["version"] == 1
