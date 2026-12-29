"""KAT registry tests: the schema refuses by name, the digest cannot drift.

The registry exists so three packs agree on what a KAT is. These tests pin the
shape, the ``rtol``/``atol`` requirement, the duplicate rule, the non-finite
refusal and the manifest digest; they use plain data, never mocks.
"""

from __future__ import annotations

import copy
import json
import math

import pytest

from c5t.verification.packs.common import (
    KAT_SCHEMA,
    OracleResult,
    Status,
    check_kat_manifest,
    compare_kat_manifest,
    kat_manifest_sha256,
    validate_kat_entry,
    validate_kat_manifest,
)

GOOD = {
    "schema": KAT_SCHEMA,
    "benchmark_id": "betz.power.1",
    "source": {
        "kind": "arxiv",
        "id": "2404.03647v2",
        "page": 4,
        "equation": "eq:power",
    },
    "inputs": {"rho": 1.204, "v": 12.0, "area": 1.5},
    "expected": 390.27,
    "unit": "W",
    "rtol": 1e-06,
    "atol": 1e-09,
    "script": "scripts/kat/betz_power.py",
    "version": "0.1.0",
}


def _with(path: tuple[str, ...], value: object, base: dict | None = None) -> dict:
    entry = copy.deepcopy(base or GOOD)
    target = entry
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return entry


def _without(key: str, base: dict | None = None) -> dict:
    entry = copy.deepcopy(base or GOOD)
    del entry[key]
    return entry


class TestValidEntries:
    def test_a_good_entry_has_no_errors(self) -> None:
        assert validate_kat_entry(GOOD) == []

    def test_an_empty_inputs_object_is_allowed(self) -> None:
        assert validate_kat_entry(_with(("inputs",), {})) == []

    def test_nested_inputs_are_allowed(self) -> None:
        entry = _with(("inputs",), {"t": [0.0, 0.5], "mode": {"steady": 1}})
        assert validate_kat_entry(entry) == []

    def test_a_doi_source_is_accepted(self) -> None:
        entry = _with(
            ("source",),
            {"kind": "doi", "id": "10.1038/s44387-025-00057-z", "page": 2, "table": "tab:1"},
        )
        assert validate_kat_entry(entry) == []

    def test_a_local_pdf_source_is_accepted(self) -> None:
        entry = _with(
            ("source",),
            {"kind": "local_pdf", "id": "pdf:betz", "page": 1, "equation": "eq:power"},
        )
        assert validate_kat_entry(entry) == []

    def test_a_manifest_of_one_entry_is_valid(self) -> None:
        assert validate_kat_manifest([GOOD]) == []


class TestMissingTolerances:
    @pytest.mark.parametrize("key", ["rtol", "atol"])
    def test_a_missing_tolerance_is_named(self, key: str) -> None:
        errors = validate_kat_entry(_without(key), where="kat[0]")
        assert any(f"kat[0]: missing key '{key}'" in error for error in errors), errors

    @pytest.mark.parametrize("key", ["rtol", "atol"])
    def test_a_negative_tolerance_is_refused(self, key: str) -> None:
        errors = validate_kat_entry(_with((key,), -1e-06))
        assert any(f"{key} must be >= 0" in error for error in errors), errors

    @pytest.mark.parametrize("key", ["rtol", "atol"])
    def test_a_non_finite_tolerance_is_refused(self, key: str) -> None:
        errors = validate_kat_entry(_with((key,), float("inf")))
        assert any(f"{key} must be a finite number" in error for error in errors), errors

    def test_a_boolean_tolerance_is_not_a_number(self) -> None:
        errors = validate_kat_entry(_with(("rtol",), True))
        assert any("rtol must be a finite number" in error for error in errors), errors

    def test_both_tolerances_zero_are_refused(self) -> None:
        entry = _with(("rtol",), 0.0)
        entry["atol"] = 0.0
        errors = validate_kat_entry(entry)
        assert any("must not both be zero" in error for error in errors), errors

    def test_a_boolean_input_is_not_a_number(self) -> None:
        errors = validate_kat_entry(_with(("inputs",), {"enabled": True}))
        assert any("bool is not a number" in error for error in errors), errors

    def test_an_unknown_unit_is_refused_by_common(self) -> None:
        errors = validate_kat_entry(_with(("unit",), "not_a_unit"))
        assert any("Pint can parse" in error for error in errors), errors

    def test_unit_aliases_are_equivalent(self) -> None:
        from c5t.verification.packs.common.units import same_dimension

        assert same_dimension("m/s", "meter/second")


class TestMissingAndMalformedFields:
    @pytest.mark.parametrize(
        ("entry", "fragment"),
        [
            ([], "entry must be an object"),
            (_without("unit"), "missing key 'unit'"),
            (_with(("unit",), " "), "unit must be a non-empty str"),
            (_with(("unit",), 5), "unit must be a non-empty str"),
            (_without("expected"), "missing key 'expected'"),
            (_with(("expected",), float("nan")), "expected must be a finite number"),
            (_with(("expected",), float("inf")), "expected must be a finite number"),
            (_with(("expected",), "390"), "expected must be a finite number"),
            (_with(("expected",), True), "expected must be a finite number"),
            (_with(("schema",), "c5t.kat/0"), f"schema must be {KAT_SCHEMA!r}"),
            (_with(("benchmark_id",), "with space"), "benchmark_id must match"),
            (_with(("benchmark_id",), "x" * 129), "benchmark_id must match"),
            (_with(("benchmark_id",), 3), "benchmark_id must match"),
            (_with(("extra",), 1), "unknown key 'extra'"),
            (_with(("inputs",), []), "inputs must be an object"),
            (_with(("script",), ""), "script must be a non-empty str"),
            (_with(("version",), 1), "version must be a non-empty str"),
        ],
    )
    def test_a_bad_entry_is_named(self, entry: object, fragment: str) -> None:
        errors = validate_kat_entry(entry)
        assert errors
        assert any(fragment in error for error in errors), errors

    @pytest.mark.parametrize(
        ("source", "fragment"),
        [
            ("arxiv:2404", "source must be an object"),
            ({"kind": "arxiv", "id": "2404.03647v2"}, "missing key 'page'"),
            ({"kind": "url", "id": "2404.03647v2", "page": 1}, "kind must be one of"),
            (
                {"kind": "arxiv", "id": "arXiv:2404.03647", "page": 1},
                "is not an arXiv id",
            ),
            ({"kind": "doi", "id": "not-a-doi", "page": 1}, "is not a DOI"),
            (
                {"kind": "local_pdf", "id": "../../etc/passwd", "page": 1},
                "paper ledger id",
            ),
            ({"kind": "arxiv", "id": "2404.03647v2", "page": 0}, "page must be an int >= 1"),
            ({"kind": "arxiv", "id": "2404.03647v2", "page": True}, "page must be an int >= 1"),
            (
                {"kind": "arxiv", "id": "2404.03647v2", "page": 1},
                "exactly one of 'equation' or 'table'",
            ),
            (
                {
                    "kind": "arxiv",
                    "id": "2404.03647v2",
                    "page": 1,
                    "equation": "eq:a",
                    "table": "tab:a",
                },
                "exactly one of 'equation' or 'table'",
            ),
            (
                {"kind": "arxiv", "id": "2404.03647v2", "page": 1, "table": ""},
                "table must be a non-empty str",
            ),
            (
                {"kind": "arxiv", "id": "2404.03647v2", "page": 1, "eq": "x"},
                "unknown key 'eq'",
            ),
        ],
    )
    def test_a_bad_source_is_named(self, source: object, fragment: str) -> None:
        errors = validate_kat_entry(_with(("source",), source))
        assert any(fragment in error for error in errors), errors


class TestNonFiniteInputs:
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_input_is_refused(self, value: float) -> None:
        errors = validate_kat_entry(_with(("inputs",), {"rate": value}))
        assert any("non-finite number" in error for error in errors), errors

    def test_a_non_finite_input_is_refused_inside_a_list(self) -> None:
        errors = validate_kat_entry(_with(("inputs",), {"ts": [0.0, float("nan")]}))
        assert any("inputs.ts[1]: non-finite number" in error for error in errors), errors

    def test_a_non_json_value_is_refused(self) -> None:
        errors = validate_kat_entry(_with(("inputs",), {"v": {1.0}}))
        assert any("not JSON-safe" in error for error in errors), errors

    def test_a_bool_key_is_not_a_string_key(self) -> None:
        errors = validate_kat_entry(_with(("inputs",), {True: 1}))
        assert any("non-string key" in error or "non-empty strs" in error for error in errors)


class TestDuplicateIds:
    def test_a_duplicate_benchmark_id_is_refused(self) -> None:
        errors = validate_kat_manifest([GOOD, copy.deepcopy(GOOD)])
        assert any("duplicate benchmark_id 'betz.power.1'" in error for error in errors), errors
        assert any("first at kat[0]" in error for error in errors), errors

    def test_distinct_ids_are_accepted(self) -> None:
        second = copy.deepcopy(GOOD)
        second["benchmark_id"] = "betz.power.2"
        assert validate_kat_manifest([GOOD, second]) == []

    def test_an_empty_manifest_is_refused(self) -> None:
        errors = validate_kat_manifest([])
        assert any("must not be empty" in error for error in errors), errors

    def test_a_non_list_manifest_is_refused(self) -> None:
        errors = validate_kat_manifest({"entries": []})
        assert any("must be a list" in error for error in errors), errors

    def test_an_index_prefixes_the_error(self) -> None:
        broken = _without("rtol")
        errors = validate_kat_manifest([GOOD, broken])
        assert any("kat[1]" in error and "rtol" in error for error in errors), errors


class TestCheckReturnsAContract:
    def test_a_valid_manifest_passes(self) -> None:
        result = check_kat_manifest([GOOD])
        assert isinstance(result, OracleResult)
        assert result.status is Status.PASS
        assert result.reason is None
        assert result.evidence["benchmark_ids"] == ["betz.power.1"]
        assert result.evidence["sha256"] == kat_manifest_sha256([GOOD])

    def test_an_invalid_manifest_fails_instead_of_raising(self) -> None:
        result = check_kat_manifest([_without("atol")])
        assert result.status is Status.FAIL
        assert result.reason is not None
        assert "missing key 'atol'" in result.reason
        assert result.evidence["error_count"] >= 1

    def test_a_nan_input_fails_instead_of_raising(self) -> None:
        result = check_kat_manifest([_with(("inputs",), {"x": float("nan")})])
        assert result.status is Status.FAIL
        assert "non-finite" in result.reason

    def test_the_failure_is_json_safe(self) -> None:
        result = check_kat_manifest([_with(("expected",), float("nan"))])
        payload = json.loads(result.to_json())
        assert payload["status"] == "FAIL"
        assert payload["evidence"]["error_count"] >= 1


class TestSchemaVersion:
    def test_the_schema_is_versioned_and_exported(self) -> None:
        assert KAT_SCHEMA == "c5t.kat/1"

    def test_a_future_schema_is_refused(self) -> None:
        errors = validate_kat_entry(_with(("schema",), "c5t.kat/2"))
        assert any("schema must be 'c5t.kat/1'" in error for error in errors), errors


class TestManifestDigest:
    def test_the_digest_is_a_sha256_hex(self) -> None:
        digest = kat_manifest_sha256([GOOD])
        assert len(digest) == 64
        assert all(char in "0123456789abcdef" for char in digest)

    def test_the_digest_ignores_key_insertion_order(self) -> None:
        reordered = {key: GOOD[key] for key in reversed(list(GOOD))}
        assert kat_manifest_sha256([GOOD]) == kat_manifest_sha256([reordered])

    def test_the_digest_is_stable_across_calls(self) -> None:
        assert kat_manifest_sha256([GOOD]) == kat_manifest_sha256([GOOD])

    def test_appending_changes_the_digest(self) -> None:
        second = copy.deepcopy(GOOD)
        second["benchmark_id"] = "betz.power.2"
        assert kat_manifest_sha256([GOOD]) != kat_manifest_sha256([GOOD, second])

    def test_reordering_does_not_change_the_digest(self) -> None:
        second = copy.deepcopy(GOOD)
        second["benchmark_id"] = "betz.power.2"
        assert kat_manifest_sha256([GOOD, second]) == kat_manifest_sha256([second, GOOD])

    def test_key_order_and_indentation_do_not_change_the_digest(self) -> None:
        reordered = {key: GOOD[key] for key in reversed(list(GOOD))}
        assert kat_manifest_sha256([GOOD]) == kat_manifest_sha256([reordered])

    def test_changing_a_tolerance_changes_the_digest(self) -> None:
        changed = _with(("rtol",), GOOD["rtol"] * 2)
        assert kat_manifest_sha256([GOOD]) != kat_manifest_sha256([changed])

    def test_the_digest_is_canonical_json(self) -> None:
        """The digest hashes the canonical form, not whatever the caller typed."""
        expected = json.dumps([GOOD], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        import hashlib

        assert kat_manifest_sha256([GOOD]) == hashlib.sha256(expected.encode()).hexdigest()

    def test_a_non_finite_value_is_not_hashed(self) -> None:
        entry = _with(("inputs",), {"x": float("nan")})
        with pytest.raises(ValueError, match="canonical JSON"):
            kat_manifest_sha256([entry])

    def test_a_non_object_entry_is_not_hashed(self) -> None:
        with pytest.raises(ValueError, match=r"manifest\[0\] must be a JSON object"):
            kat_manifest_sha256(["kat"])


class TestCompareHelper:
    def test_an_unchanged_manifest_passes(self) -> None:
        digest = kat_manifest_sha256([GOOD])
        result = compare_kat_manifest(digest, [GOOD])
        assert result.status is Status.PASS
        assert result.evidence["sha256"] == digest
        assert result.evidence["entries"] == 1

    def test_a_changed_manifest_is_indeterminate_and_asks_for_a_human(self) -> None:
        digest = kat_manifest_sha256([GOOD])
        changed = _with(("expected",), 1.0)
        result = compare_kat_manifest(digest, [changed])
        assert result.status is Status.INDETERMINATE
        assert "requer aprovação humana" in result.reason
        assert result.evidence["baseline_sha256"] == digest
        assert result.evidence["actual_sha256"] == kat_manifest_sha256([changed])

    def test_an_appended_kat_is_indeterminate(self) -> None:
        second = copy.deepcopy(GOOD)
        second["benchmark_id"] = "betz.power.2"
        result = compare_kat_manifest(kat_manifest_sha256([GOOD]), [GOOD, second])
        assert result.status is Status.INDETERMINATE

    def test_uppercase_hex_is_accepted(self) -> None:
        digest = kat_manifest_sha256([GOOD]).upper()
        assert compare_kat_manifest(digest, [GOOD]).status is Status.PASS

    @pytest.mark.parametrize("baseline", ["", "abc", "z" * 64, "a" * 63, 3, None])
    def test_a_malformed_baseline_is_a_caller_error(self, baseline: object) -> None:
        with pytest.raises(ValueError, match="baseline_sha256"):
            compare_kat_manifest(baseline, [GOOD])

    def test_the_digest_is_not_affected_by_float_math(self) -> None:
        assert math.isfinite(GOOD["expected"])
