"""Symbol -> unit table tests: one symbol, one unit, or a named refusal."""

from __future__ import annotations

import copy

import pytest

from c5t.verification.packs.common import (
    SYMBOL_TABLE_SCHEMA,
    OracleResult,
    Status,
    check_symbol_table,
    validate_symbol_entry,
    validate_symbol_rows,
    validate_symbol_table,
)

GOOD = {
    "schema": SYMBOL_TABLE_SCHEMA,
    "symbols": {
        "rho": {"unit": "kg/m^3", "domain": [0.5, 2.0], "assumptions": ["positive"]},
        "v": {"unit": "m/s", "description": "wind speed"},
        "P": {"unit": "W"},
    },
}

ROWS = [
    {"symbol": "rho", "unit": "kg/m^3"},
    {"symbol": "v", "unit": "m/s"},
]


def _with(path: tuple[str, ...], value: object, base: dict | None = None) -> dict:
    table = copy.deepcopy(base or GOOD)
    target = table
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return table


class TestValidTables:
    def test_a_good_table_has_no_errors(self) -> None:
        assert validate_symbol_table(GOOD) == []

    def test_a_table_of_just_units_is_valid(self) -> None:
        assert validate_symbol_table({"x": {"unit": "m"}, "t": {"unit": "s"}}) == []

    def test_the_row_form_is_valid(self) -> None:
        assert validate_symbol_rows(ROWS) == []

    def test_a_domain_and_assumptions_table_is_valid(self) -> None:
        table = _with(
            ("symbols", "rho"),
            {"unit": "kg/m^3", "domain": [0.5, 2.0], "assumptions": ["positive", "real"]},
        )
        assert validate_symbol_table(table) == []


class TestMissingUnits:
    def test_a_symbol_without_a_unit_is_refused(self) -> None:
        table = _with(("symbols", "v"), {"description": "no unit"})
        errors = validate_symbol_table(table)
        assert any("missing key 'unit'" in error for error in errors), errors

    @pytest.mark.parametrize("unit", ["", "  ", 5, None, ["m"]])
    def test_an_empty_or_non_string_unit_is_refused(self, unit: object) -> None:
        errors = validate_symbol_entry("v", {"unit": unit})
        assert any("unit must be a non-empty str" in error for error in errors), errors

    def test_a_row_without_a_unit_is_refused(self) -> None:
        errors = validate_symbol_rows([{"symbol": "v"}])
        assert any("missing key 'unit'" in error for error in errors), errors

    def test_a_row_without_a_symbol_is_refused(self) -> None:
        errors = validate_symbol_rows([{"unit": "m"}])
        assert any("row[0].symbol must be a non-empty str" in error for error in errors), errors


class TestDuplicates:
    def test_a_duplicate_symbol_is_refused(self) -> None:
        rows = [*ROWS, {"symbol": "v", "unit": "km/h"}]
        errors = validate_symbol_rows(rows)
        assert any("duplicate symbol 'v'" in error for error in errors), errors
        assert any("first at row[1]" in error for error in errors), errors

    def test_distinct_symbols_are_accepted(self) -> None:
        assert validate_symbol_rows([*ROWS, {"symbol": "P", "unit": "W"}]) == []

    def test_an_empty_table_is_refused(self) -> None:
        errors = validate_symbol_table({"schema": SYMBOL_TABLE_SCHEMA, "symbols": {}})
        assert any("must not be empty" in error for error in errors), errors

    def test_an_empty_row_list_is_refused(self) -> None:
        assert any("must not be empty" in e for e in validate_symbol_rows([]))


class TestMalformedRows:
    @pytest.mark.parametrize(
        ("entry", "fragment"),
        [
            ({"unit": "m", "color": "red"}, "unknown key 'color'"),
            ({"unit": "m", "description": 5}, "description must be a non-empty str"),
            ({"unit": "m", "domain": [1.0]}, "domain must be [lo, hi]"),
            ({"unit": "m", "domain": [2, 1]}, "lo < hi"),
            ({"unit": "m", "domain": [0.0, float("inf")]}, "domain must be [lo, hi]"),
            ({"unit": "m", "domain": [False, 1.0]}, "domain must be [lo, hi]"),
            ({"unit": "m", "assumptions": "positive"}, "assumptions must be a list of str"),
            ({"unit": "m", "assumptions": ["complex"]}, "unknown assumption"),
            ("m", "must be an object"),
        ],
    )
    def test_a_bad_row_is_named(self, entry: object, fragment: str) -> None:
        errors = validate_symbol_entry("v", entry)
        assert any(fragment in error for error in errors), errors

    def test_assumptions_must_match_the_domain(self) -> None:
        entry = {"unit": "m", "domain": [-1.0, 1.0], "assumptions": ["positive"]}
        errors = validate_symbol_entry("v", entry)
        assert any("positive requires domain lo > 0" in error for error in errors), errors

    def test_a_contradictory_pair_is_refused(self) -> None:
        entry = {"unit": "m", "domain": [-1.0, 1.0], "assumptions": ["positive", "negative"]}
        errors = validate_symbol_entry("v", entry)
        assert any("contradictory assumptions" in error for error in errors), errors

    @pytest.mark.parametrize("ident", ["1v", "a b", "lambda", "x" * 65, ""])
    def test_a_bad_symbol_name_is_refused(self, ident: str) -> None:
        errors = validate_symbol_entry(ident, {"unit": "m"})
        assert any("symbol must match" in error for error in errors), errors

    def test_a_non_string_symbol_is_refused(self) -> None:
        assert validate_symbol_entry(3, {"unit": "m"})

    def test_a_bad_row_schema_is_refused(self) -> None:
        table = _with(("schema",), "c5t.verification.loop.symbols/0")
        errors = validate_symbol_table(table)
        assert any(f"schema must be {SYMBOL_TABLE_SCHEMA!r}" in error for error in errors), errors

    def test_the_symbols_key_is_required_once_the_schema_is_declared(self) -> None:
        errors = validate_symbol_table({"schema": SYMBOL_TABLE_SCHEMA})
        assert any("missing key 'symbols'" in error for error in errors), errors

    def test_an_unknown_table_key_is_refused(self) -> None:
        errors = validate_symbol_table(_with(("extra",), 1))
        assert any("unknown key 'extra'" in error for error in errors), errors


class TestCheckReturnsAContract:
    def test_a_valid_table_passes(self) -> None:
        result = check_symbol_table(GOOD)
        assert isinstance(result, OracleResult)
        assert result.status is Status.PASS
        assert result.evidence["count"] == 3
        assert result.evidence["symbols"] == sorted(GOOD["symbols"])

    def test_an_invalid_table_fails_instead_of_raising(self) -> None:
        result = check_symbol_table(_with(("symbols", "v"), {"description": "no unit"}))
        assert result.status is Status.FAIL
        assert "missing key 'unit'" in result.reason
        assert result.evidence["error_count"] >= 1

    def test_a_duplicate_row_list_fails_instead_of_raising(self) -> None:
        result = check_symbol_table({"symbols": {"v": "m/s"}})
        assert result.status is Status.FAIL

    def test_the_bare_mapping_form_passes(self) -> None:
        result = check_symbol_table({"v": {"unit": "m/s"}})
        assert result.status is Status.PASS
        assert result.evidence["symbols"] == ["v"]

    def test_the_example_table_round_trips_through_json(self) -> None:
        import json

        assert json.loads(json.dumps(GOOD)) == GOOD
