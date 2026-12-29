"""ecvt.equations: each hand-checked (CONFERE) equation line is computed again, with a receipt.

A line that reproduces and whose source is locked becomes CITED; one that reproduces with no
locked source stays HYPOTHESIS (the number holds, nothing backs it yet). A line whose number
doesn't reproduce is FAIL. Receipts go to `receipts_out` in the receipt v2 shape Anexo A reads.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from c5t.core.locked import sha256_file

from .formula import FormulaError, evaluate
from .result import CheckResult, Status
from .units import registry

VERSION = "0.1.0"


def _locked_sources(path: Path) -> set[str]:
    data = tomllib.loads(path.read_text("utf-8")).get("source", {})
    return {sid for sid, s in data.items() if s.get("sha256") or s.get("doi")}


def _one(eq: dict, ureg, locked: set[str]) -> dict:
    names = {
        k: ureg.Quantity(v["value"], v.get("unit", "dimensionless"))
        for k, v in eq["values"].items()
    }
    want = ureg.Quantity(eq["expected"]["value"], eq["expected"].get("unit", "dimensionless"))
    try:
        got = evaluate(eq["expr"], names, ureg)
        got = (got if hasattr(got, "to") else got * ureg.dimensionless).to(want.units)
    except (FormulaError, ArithmeticError) as exc:
        return {"id": eq["id"], "verdict": "INDETERMINATE", "why": str(exc)}
    except Exception as exc:  # noqa: BLE001 - Pint raises its own unit errors
        return {"id": eq["id"], "verdict": "INDETERMINATE", "why": f"units don't fit: {exc}"}
    tol = float(eq.get("rel_tol", 1e-6))
    ok = abs(got.magnitude - want.magnitude) <= tol * max(abs(want.magnitude), 1e-300)
    origin = "CITED" if eq.get("source") in locked else "HYPOTHESIS"
    return {
        "id": eq["id"],
        "verdict": "PASS" if ok else "FAIL",
        "origin": origin,
        "got": float(got.magnitude),
        "want": float(want.magnitude),
        "unit": f"{want.units:~}",
        "why": "" if ok else f"computed {got.magnitude:.6g}, the line says {want.magnitude:.6g}",
    }


def _receipt(eq: dict, line: dict, hashes: dict, reproduce: str) -> dict:
    out = {
        "schema": "c5t.receipt.v2",
        "claim_id": eq["id"],
        "claim": eq["claim"],
        "layer": str(eq.get("layer", "1")),
        "method": "equation recomputed with units",
        "verdict": line["verdict"],
        "tool": {"name": "c5t-ecvt", "version": VERSION},
        "hashes": hashes,
        "reproduce": reproduce,
        "origin": line.get("origin", "HYPOTHESIS"),
        "limit": f"rel_tol {eq.get('rel_tol', 1e-6)}",
    }
    if "got" in line:
        out.update(value=f"{line['got']:.6f}".rstrip("0").rstrip(".") or "0", unit=line["unit"])
    return out


def _summary(lines: list[dict], evidence: dict, sources: str) -> CheckResult:
    bad = [f"{x['id']}: {x['why']}" for x in lines if x["verdict"] == "FAIL"]
    open_ = [f"{x['id']}: {x['why']}" for x in lines if x["verdict"] == "INDETERMINATE"]
    cited = sum(1 for x in lines if x.get("origin") == "CITED" and x["verdict"] == "PASS")
    if bad:
        return CheckResult(cited, "cited lines", Status.FAIL, evidence, "; ".join(bad))
    if open_:
        return CheckResult(cited, "cited lines", Status.INDETERMINATE, evidence, "; ".join(open_))
    evidence["reference"] = sources
    why = f"{len(lines)} lines reproduce; {cited} cited, {len(lines) - cited} still HYPOTHESIS"
    return CheckResult(cited, "cited lines", Status.PASS, evidence, why)


def check_equations(data: dict, base: Path) -> CheckResult:
    eq_path, src_path = base / data["equations"], base / data["sources"]
    evidence: dict = {"equations": data["equations"], "sources": data["sources"]}
    try:
        ureg, _pint = registry()
    except Exception as exc:  # noqa: BLE001 - ToolMissingError when Pint is absent
        return CheckResult(None, "", Status.SKIPPED, evidence, str(exc))
    eqs = [
        e for e in tomllib.loads(eq_path.read_text("utf-8"))["eq"] if e.get("status") == "CONFERE"
    ]
    lines = [_one(eq, ureg, _locked_sources(src_path)) for eq in eqs]
    evidence["lines"] = lines
    hashes = {
        "input": sha256_file(eq_path),
        "criterion": sha256_file(src_path),
        "toolchain": "sha256:" + sha256_file(Path(__file__))[7:],
    }
    if data.get("receipts_out"):
        out = base / data["receipts_out"]
        reproduce = f"c5t-ecvt-check ecvt.equations --input {data.get('input_name', 'input.json')}"
        text = "".join(
            json.dumps(_receipt(e, x, hashes, reproduce), sort_keys=True) + "\n"
            for e, x in zip(eqs, lines, strict=True)
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")
        evidence["receipts"] = data["receipts_out"]
    return _summary(lines, evidence, data["sources"])
