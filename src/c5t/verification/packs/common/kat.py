"""Known-Answer Tests: versioned registry entries and their manifest digest.

A KAT is one benchmark the packs can replay: a citation into ``sources.toml``,
the inputs, the expected number with its unit, the tolerances the answer is
allowed to move within, and the script that computed it. The shape lives here
rather than in each consumer so ``phys``, ``control`` and ``paper`` cannot
disagree about what a KAT is.

Shape (``schema`` = :data:`KAT_SCHEMA`):::

    {"schema": "c5t.kat/1",
     "benchmark_id": "betz.power.1",
     "source": {"kind": "arxiv", "id": "2404.03647v2",
                "page": 4, "equation": "eq:power"},
     "inputs": {"rho": 1.204, "v": 12.0, "area": 1.5},
     "expected": 390.27,
     "unit": "W",
     "rtol": 1e-06,
     "atol": 1e-09,
     "script": "scripts/kat/betz_power.py",
     "version": "0.1.0"}

``rtol`` and ``atol`` are required and their absence is an error, because a
benchmark without a tolerance cannot be replayed and silently becomes an
opinion. ``inputs`` may be empty, but whatever it holds must be JSON-safe and
finite: a manifest containing ``NaN`` cannot be hashed deterministically.

Two layers of checking:

* :func:`validate_kat_entry` / :func:`validate_kat_manifest` return the list of
  structural errors and never raise for bad *data*; :func:`check_kat_manifest`
  turns that list into the shared :class:`~c5t.verification.packs.common.contract.OracleResult`
  (``PASS`` or ``FAIL`` with the errors in ``reason``/``evidence``).
* :func:`kat_manifest_sha256` hashes the canonical JSON of the ordered
  entries, and :func:`compare_kat_manifest` answers whether that digest still
  matches a recorded baseline. The digest is **append-only in effect**: it
  covers the entries in order, so appending a KAT changes it by construction
  and no reordering or removal can go unnoticed. A changed digest is not a
  failure of the pack — it is a fact that needs a human, so the verdict is
  ``INDETERMINATE`` and the reason says so, per ADR-0032 section 3.

Nothing here writes a file: the manifest is a value the caller owns.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .contract import OracleResult, Status
from .units import UnitError, parse_unit

__all__ = [
    "KAT_SCHEMA",
    "KAT_SOURCE_KINDS",
    "check_kat_manifest",
    "compare_kat_manifest",
    "kat_manifest_sha256",
    "validate_kat_entry",
    "validate_kat_manifest",
]

#: Schema id a KAT entry declares in its ``schema`` key.
KAT_SCHEMA = "c5t.kat/1"

#: Provenance kinds a KAT may cite. ``local_pdf`` names an entry of the paper
#: ledger, so its id is the ledger id (``pdf:betz2020``), never a filesystem path.
KAT_SOURCE_KINDS = frozenset({"arxiv", "doi", "local_pdf"})

MAX_BENCHMARK_ID = 128
MAX_TEXT = 2000

_BENCHMARK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:#-]*")
_ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}(v\d+)?")
_DOI = re.compile(r"10\.\d{4,9}/[A-Za-z0-9._;()/:-]+")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_LOCAL_PDF_ID = re.compile(r"pdf:[A-Za-z0-9][A-Za-z0-9._-]*")

_KAT_KEYS = frozenset(
    {
        "schema",
        "benchmark_id",
        "source",
        "inputs",
        "expected",
        "unit",
        "rtol",
        "atol",
        "script",
        "version",
    }
)
_SOURCE_REQUIRED = frozenset({"kind", "id", "page"})
_SOURCE_OPTIONAL = frozenset({"equation", "table"})


def _key_errors(obj: Mapping, required: set[str], optional: set[str], where: str) -> list[str]:
    """Missing and unknown keys, named one per error."""
    errors = [f"{where}: missing key {key!r}" for key in sorted(required - set(obj))]
    extra = sorted(str(key) for key in set(obj) - required - optional)
    errors += [f"{where}: unknown key {key!r}" for key in extra]
    return errors


def _finite(value: object) -> bool:
    """A real finite number; ``bool`` is not one."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _text_errors(value: object, where: str) -> list[str]:
    """A text field must be a non-blank ``str`` within bounds."""
    if not isinstance(value, str) or not value.strip():
        return [f"{where} must be a non-empty str"]
    if len(value) > MAX_TEXT:
        return [f"{where} must be <= {MAX_TEXT} characters"]
    return []


def _mapping_errors(value, where):
    errors: list[str] = []
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{where}: mapping keys must be non-empty strs")
            continue
        errors += _json_errors(item, f"{where}.{key}")
    return errors


def _json_errors(value: object, where: str) -> list[str]:
    """Walk ``value`` and name every part JSON cannot round-trip.

    The KAT manifest is hashed, so an input that ``json.dumps`` would refuse
    (``NaN``/``Infinity``, a non-string key, a ``set``) must be refused here,
    where the error can still say which input it was.
    """
    if isinstance(value, bool):
        return [f"{where}: bool is not a number"]
    if value is None or isinstance(value, (str, int)):
        return []
    if isinstance(value, float):
        if not math.isfinite(value):
            return [f"{where}: non-finite number {value!r}"]
        return []
    if isinstance(value, Mapping):
        return _mapping_errors(value, where)
    if isinstance(value, (list, tuple)):
        errors = []
        for index, item in enumerate(value):
            errors += _json_errors(item, f"{where}[{index}]")
        return errors
    return [f"{where}: {type(value).__name__} is not JSON-safe"]


def _check_source_id(source, kind, where, errors):
    ident = source.get("id")
    if "id" in source:
        if not isinstance(ident, str) or not ident.strip():
            errors.append(f"{where}.id must be a non-empty str")
        elif kind == "arxiv" and not _ARXIV_ID.fullmatch(ident):
            errors.append(f"{where}.id {ident!r} is not an arXiv id (e.g. 2404.03647v2)")
        elif kind == "doi" and not _DOI.fullmatch(ident):
            errors.append(f"{where}.id {ident!r} is not a DOI (e.g. 10.1038/s44387-025-00057-z)")
        elif kind == "local_pdf" and not _LOCAL_PDF_ID.fullmatch(ident):
            errors.append(
                f"{where}.id {ident!r} must be a paper ledger id like 'pdf:betz2020' "
                "(letters, digits, dot, dash, underscore or colon)"
            )


def _check_locator(source, where, errors):
    page = source.get("page")
    if "page" in source and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        errors.append(f"{where}.page must be an int >= 1")

    locators = [key for key in ("equation", "table") if key in source]
    if len(locators) != 1:
        errors.append(f"{where}: exactly one of 'equation' or 'table' is required")
    for key in locators:
        errors += _text_errors(source[key], f"{where}.{key}")


def _source_errors(source: object, where: str) -> list[str]:
    """Validate the citation: kind, its id spelling, page and locator."""
    if not isinstance(source, Mapping):
        return [f"{where}: source must be an object"]
    errors = _key_errors(source, set(_SOURCE_REQUIRED), set(_SOURCE_OPTIONAL), where)
    kind = source.get("kind")
    if kind not in KAT_SOURCE_KINDS:
        allowed = ", ".join(sorted(KAT_SOURCE_KINDS))
        errors.append(f"{where}.kind must be one of: {allowed}")

    _check_source_id(source, kind, where, errors)

    _check_locator(source, where, errors)
    return errors


def _check_benchmark_source(entry, where, errors):
    benchmark_id = entry.get("benchmark_id")
    if "benchmark_id" in entry and (
        not isinstance(benchmark_id, str)
        or len(benchmark_id) > MAX_BENCHMARK_ID
        or not _BENCHMARK_ID.fullmatch(benchmark_id)
    ):
        errors.append(
            f"{where}.benchmark_id must match {_BENCHMARK_ID.pattern}, "
            f"<= {MAX_BENCHMARK_ID} characters"
        )

    if "source" in entry:
        errors += _source_errors(entry["source"], f"{where}.source")


def _check_benchmark_values(entry, where, errors):
    if "inputs" in entry:
        inputs = entry["inputs"]
        if not isinstance(inputs, Mapping):
            errors.append(f"{where}.inputs must be an object")
        else:
            errors += _json_errors(inputs, f"{where}.inputs")

    expected = entry.get("expected")
    if "expected" in entry and not _finite(expected):
        errors.append(f"{where}.expected must be a finite number")


def _check_benchmark_unit(entry, where, errors):
    if "unit" in entry:
        errors += _text_errors(entry["unit"], f"{where}.unit")
        if isinstance(entry["unit"], str) and entry["unit"].strip():
            try:
                parse_unit(entry["unit"])
            except UnitError as exc:
                errors.append(f"{where}.unit: {exc}")


def _check_tolerances(entry, where, errors):
    for key in ("rtol", "atol"):
        if key not in entry:
            continue
        value = entry[key]
        if not _finite(value):
            errors.append(f"{where}.{key} must be a finite number")
        elif value < 0:
            errors.append(f"{where}.{key} must be >= 0")
    if all(key in entry and _finite(entry[key]) and entry[key] == 0 for key in ("rtol", "atol")):
        errors.append(f"{where}: rtol and atol must not both be zero")


def validate_kat_entry(entry: object, where: str = "kat") -> list[str]:
    """Structural errors for one KAT entry; an empty list means valid.

    ``where`` prefixes every error, so a manifest can report
    ``kat[3]: missing key 'rtol'`` instead of an index-less message.
    """
    if not isinstance(entry, Mapping):
        return [f"{where}: entry must be an object"]
    errors = _key_errors(entry, set(_KAT_KEYS), set(), where)

    if "schema" in entry and entry["schema"] != KAT_SCHEMA:
        errors.append(f"{where}: schema must be {KAT_SCHEMA!r}")

    _check_benchmark_source(entry, where, errors)

    _check_benchmark_values(entry, where, errors)

    _check_benchmark_unit(entry, where, errors)

    _check_tolerances(entry, where, errors)

    for key in ("script", "version"):
        if key in entry:
            errors += _text_errors(entry[key], f"{where}.{key}")
    return errors


def validate_kat_manifest(entries: object) -> list[str]:
    """Structural errors for a whole manifest, including duplicate ids.

    A duplicate ``benchmark_id`` makes a KAT ambiguous ("the same id would
    answer two questions"), so it is refused at the manifest layer: it is the
    only layer that sees more than one entry.
    """
    if not isinstance(entries, (list, tuple)):
        return [f"manifest must be a list of KAT entries, got {type(entries).__name__}"]
    if not entries:
        return ["manifest must not be empty"]

    errors: list[str] = []
    seen: dict[str, int] = {}
    for index, entry in enumerate(entries):
        where = f"kat[{index}]"
        errors += validate_kat_entry(entry, where)
        if not isinstance(entry, Mapping):
            continue
        benchmark_id = entry.get("benchmark_id")
        if not isinstance(benchmark_id, str):
            continue
        if benchmark_id in seen:
            errors.append(
                f"{where}: duplicate benchmark_id {benchmark_id!r} "
                f"(first at kat[{seen[benchmark_id]}])"
            )
        else:
            seen[benchmark_id] = index
    return errors


def check_kat_manifest(entries: object) -> OracleResult:
    """The manifest as a verdict: ``PASS``, or ``FAIL`` with every error named."""
    errors = validate_kat_manifest(entries)
    if errors:
        return OracleResult(
            check="kat.manifest",
            status=Status.FAIL,
            evidence={"errors": errors, "error_count": len(errors)},
            reason="invalid KAT manifest: " + "; ".join(errors),
        )
    manifest = list(entries)
    ids = [entry["benchmark_id"] for entry in manifest]
    digest = kat_manifest_sha256(manifest)
    return OracleResult(
        check="kat.manifest",
        status=Status.PASS,
        evidence={"benchmark_ids": ids, "sha256": digest},
    )


def _manifest_entries(entries: object) -> list[dict[str, Any]]:
    """Prove ``entries`` is a list/tuple of JSON objects before serialising."""
    if not isinstance(entries, (list, tuple)):
        raise ValueError(f"manifest must be a list or tuple, got {type(entries).__name__}")
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"manifest[{index}] must be a JSON object, got {type(entry).__name__}")
    return list(entries)


def kat_manifest_sha256(entries: Sequence[dict[str, Any]]) -> str:
    """SHA-256 of the canonical JSON of the ordered KAT entries.

    Canonical means ``sort_keys``, no insignificant whitespace, ASCII escapes
    and ``allow_nan=False``: two manifests that encode the same value hash the
    same on any machine, and a manifest holding a non-finite number is refused
    rather than hashed into an unstable digest.

    The entries are hashed **in order**. Appending a KAT changes the digest by
    construction, and so does reordering or removing one: the digest is the
    append-only record the ADR asks for.
    """
    items = sorted(_manifest_entries(entries), key=lambda entry: str(entry["benchmark_id"]))
    try:
        text = json.dumps(
            items,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"KAT manifest is not canonical JSON: {exc}") from exc
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compare_kat_manifest(baseline_sha256: str, entries: Sequence[dict[str, Any]]) -> OracleResult:
    """Compare a manifest's digest against the digest recorded in Base B.

    ``PASS`` means unchanged. Anything else is ``INDETERMINATE``: the pack
    cannot approve a KAT edit, and ADR-0032 section 3 makes a changed manifest a
    human decision, so the reason says ``requer aprovação humana``.

    A malformed baseline is a caller bug, not a fact about the benchmark, and
    raises ``ValueError`` rather than pretending to be a verdict.
    """
    baseline = baseline_sha256.strip().lower() if isinstance(baseline_sha256, str) else ""
    if not _HEX64.fullmatch(baseline):
        raise ValueError("baseline_sha256 must be 64 lowercase hex characters")

    actual = kat_manifest_sha256(entries)
    if actual == baseline:
        return OracleResult(
            check="kat.manifest",
            status=Status.PASS,
            evidence={"sha256": actual, "entries": len(entries)},
        )
    return OracleResult(
        check="kat.manifest",
        status=Status.INDETERMINATE,
        evidence={
            "baseline_sha256": baseline,
            "actual_sha256": actual,
            "entries": len(entries),
        },
        reason=(
            "KAT manifest changed against the recorded baseline "
            f"({baseline[:12]} -> {actual[:12]}): requer aprovação humana"
        ),
    )
