"""Physics KAT manifest: analytical benchmarks checked with the shared schema and Pint.

Each entry is a common ``c5t.kat/1`` entry (source, unit, ``rtol``/``atol``,
expected) plus three physics keys: ``domain`` (``{"min", "max"}`` bounds in the
entry's unit), ``assumptions`` (non-empty list of text) and ``actual`` (the value
under test, same unit). Structure is judged by ``c5t.verification.packs.common.validate_kat_entry``
and the comparison by ``close_quantities``; nothing here evaluates physics.

Verdict per entry: invalid or incomplete entry, out-of-domain or non-finite value
is ``INDETERMINATE``; ``actual`` outside the declared tolerance is ``FAIL``;
otherwise ``PASS``. The manifest verdict is the worst entry. No defaults anywhere.

Provenance: a ``doi`` or ``local_pdf`` source must match the Paper ledger, else the
entry is ``INDETERMINATE``. The caller injects ``ledger`` as ``{ledger_id: page}``
taken from the ``local_pdf`` rows of ``sources.toml`` (a DOI's id is ``doi:<doi>``,
a local PDF's is its ``pdf:...`` id). This pack neither reads nor authenticates the file.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from c5t.verification.packs.common import (
    OracleResult,
    Status,
    UnitError,
    close_quantities,
    validate_kat_entry,
)

__all__ = [
    "KAT_CHECK_ID",
    "PENDING_KAT_SOURCES",
    "PHYS_KATS",
    "PHYS_KAT_KEYS",
    "check_kat_manifest",
]

KAT_CHECK_ID = "kat.phys"
PHYS_KAT_KEYS = frozenset({"domain", "assumptions", "actual"})


def _num(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _check_assumptions(extra, errors):
    assumptions = extra.get("assumptions")
    if "assumptions" in extra and (
        not isinstance(assumptions, list)
        or not assumptions
        or not all(isinstance(a, str) and a.strip() for a in assumptions)
    ):
        errors.append("assumptions must be a non-empty list of non-blank str")


def _check_domain(extra, errors):
    domain = extra.get("domain")
    if "domain" in extra and (
        not isinstance(domain, Mapping)
        or set(domain) != {"min", "max"}
        or not all(_num(v) for v in domain.values())
        or domain["min"] > domain["max"]
    ):
        errors.append("domain must be {'min': number, 'max': number} with min <= max")


def _entry_problems(entry: Mapping) -> tuple[list[str], bool]:
    """Problems of one entry and whether it is safe to compare."""
    extra = {k: v for k, v in entry.items() if k in PHYS_KAT_KEYS}
    errors = [f"missing key {k!r}" for k in sorted(PHYS_KAT_KEYS - set(entry))]
    errors += validate_kat_entry({k: v for k, v in entry.items() if k not in PHYS_KAT_KEYS}, "kat")
    _check_assumptions(extra, errors)
    if "actual" in extra and not _num(extra["actual"]):
        errors.append("actual must be a finite number")
    _check_domain(extra, errors)
    return errors, not errors


def _ledger_id(source: Mapping) -> str:
    return f"doi:{source['id']}" if source["kind"] == "doi" else source["id"]


def _ledger_problem(source: Mapping, ledger: object) -> str | None:
    if source["kind"] not in ("doi", "local_pdf"):
        return None
    ident = _ledger_id(source)
    if not isinstance(ledger, Mapping) or ident not in ledger:
        return f"no ledger entry for {ident!r}"
    page = ledger[ident]
    if type(page) is not int or page != source["page"]:  # bool must not pass as page 1
        return f"page mismatch for {ident!r}: cited {source['page']}, ledger {page!r}"
    return None


def _judge(entry: Mapping, ledger: object) -> tuple[Status, str | None]:
    errors, ok = _entry_problems(entry)
    if not ok:
        return Status.INDETERMINATE, "; ".join(errors)
    problem = _ledger_problem(entry["source"], ledger)
    if problem:
        return Status.INDETERMINATE, problem
    low, high = entry["domain"]["min"], entry["domain"]["max"]
    for key in ("expected", "actual"):
        if not low <= entry[key] <= high:
            return Status.INDETERMINATE, f"{key} {entry[key]!r} outside domain [{low}, {high}]"
    try:
        close = close_quantities(
            entry["actual"], entry["unit"], entry["expected"], entry["unit"],
            rtol=entry["rtol"], atol=entry["atol"],
        )  # fmt: skip
    except UnitError as exc:
        return Status.INDETERMINATE, str(exc)
    return (
        (Status.PASS, None)
        if close
        else (Status.FAIL, "actual differs from expected beyond rtol/atol")
    )


def _manifest_rows(manifest, ledger):
    rows: list[dict[str, object]] = []
    seen: set[object] = set()
    for index, entry in enumerate(manifest):
        if not isinstance(entry, Mapping):
            status, reason = Status.INDETERMINATE, "entry must be an object"
        else:
            status, reason = _judge(entry, ledger)
            ident = entry.get("benchmark_id")
            if ident in seen:
                status, reason = Status.INDETERMINATE, f"duplicate benchmark_id {ident!r}"
            seen.add(ident)
        rows.append({
            "index": index,
            "benchmark_id": entry.get("benchmark_id") if isinstance(entry, Mapping) else None,
            "status": status.value,
            "reason": reason,
        })  # fmt: skip
    return rows


def check_kat_manifest(manifest: object, ledger: object = None) -> OracleResult:
    """Judge every physics KAT; the worst per-entry status is the manifest status."""
    if not isinstance(manifest, (list, tuple)) or not manifest:
        return OracleResult(
            check=KAT_CHECK_ID,
            status=Status.INDETERMINATE,
            reason="manifest must be a non-empty list of KAT entries",
        )
    rows = _manifest_rows(manifest, ledger)
    bad = [r for r in rows if r["status"] != Status.PASS.value]
    worst = (
        Status.INDETERMINATE
        if any(r["status"] == Status.INDETERMINATE.value for r in bad)
        else Status.FAIL
        if bad
        else Status.PASS
    )
    return OracleResult(
        check=KAT_CHECK_ID,
        status=worst,
        evidence={"entries": rows},
        reason=None if not bad else "; ".join(f"{r['benchmark_id']}: {r['reason']}" for r in bad),
    )


def _kat(bid, source, inputs, expected, unit, domain, assumptions, rtol, atol, script):
    return {
        "schema": "c5t.kat/1",
        "benchmark_id": bid,
        "source": source,
        "inputs": inputs,
        "expected": expected,
        "actual": expected,
        "unit": unit,
        "domain": domain,
        "assumptions": assumptions,
        "rtol": rtol,
        "atol": atol,
        "script": script,
        "version": "0.1.0",
    }


PENDING_KAT_SOURCES: tuple[dict, ...] = (
    {
        "benchmark_id": "phys.msd.undamped.1",
        "reason": "Rao PDF/ledger pending",
        "source": {
            "kind": "local_pdf",
            "id": "pdf:rao-mechanical-vibrations-2017",
            "page": "unverified",
        },
    },
    {
        "benchmark_id": "phys.heat.mode.1",
        "reason": "Carslaw/Jaeger PDF/ledger pending",
        "source": {"kind": "local_pdf", "id": "pdf:carslaw-jaeger-1959", "page": "unverified"},
    },
    {
        "benchmark_id": "phys.rc.charge.1",
        "reason": "Horowitz/Hill PDF/ledger pending",
        "source": {
            "kind": "local_pdf",
            "id": "pdf:horowitz-hill-art-of-electronics-2015",
            "page": "unverified",
        },
    },
)

# Expected values are the closed forms evaluated once; tests replay them through the
# phys exact checks. Pages/equations cite the textbook locators and need human
# confirmation against the books (no network was available to confirm them).
PHYS_KATS: tuple[dict, ...] = (
    _kat(
        "phys.mms.heat_source.1",
        {"kind": "doi", "id": "10.2514/2.457", "page": 3,
         "equation": "f=u_t-alpha u_xx for manufactured u"},
        {"solution": "exp(-t)*sin(x)", "alpha": 0.5, "point": [0.3, 0.2]},
        -0.12097574067479967, "dimensionless", {"min": -1.0, "max": 1.0},
        ["u_t = alpha u_xx + f", "smooth manufactured u", "alpha>0"],
        1e-9, 1e-12, "c5t.verification.packs.phys.exact.check_mms_heat_source",
    ),
    _kat(
        "phys.energy.oscillator.1",
        {"kind": "doi", "id": "10.1007/3-540-30666-8", "page": 5,
         "equation": "H(p,q)=p^2/2+q^2/2 conserved"},
        {"initial": 0.5, "energy_in": 0.0, "energy_out": 0.0},
        0.5, "J", {"min": 0.0, "max": 1.0},
        ["unit mass and stiffness", "no dissipation", "isolated system"],
        1e-12, 1e-12, "c5t.verification.packs.phys.energy.check_energy_balance",
    ),
)  # fmt: skip
