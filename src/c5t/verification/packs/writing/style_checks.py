"""Runs the style.* checks: contract, same content in two styles, reproducible PDF, parity."""

from __future__ import annotations

import tempfile
from pathlib import Path

from c5t.verification.packs.writing import invariant, parity
from c5t.verification.packs.writing.build import compile_pdf, engine_version
from c5t.verification.packs.writing.contract import contract_problems
from c5t.verification.packs.writing.hashing import sha256_file, sha256_text
from c5t.verification.packs.writing.inputs import CheckInput, count_result
from c5t.verification.packs.writing.report import render
from c5t.verification.packs.writing.result import BadInputError, CheckResult
from c5t.verification.packs.writing.style import Style


def _tex(inp: CheckInput, style: Style) -> tuple[str, str]:
    """The document to judge: a given ``tex`` file, or the report rendered in the style."""
    if inp.has("tex"):
        path = inp.path("tex")
        return path.read_text("utf-8"), path.name
    return render(inp.sources(), style), "rendered report"


def contract(inp: CheckInput) -> CheckResult:
    """The document meets the style contract."""
    style = inp.style()
    tex, what = _tex(inp, style)
    evidence = {**inp.evidence(style), "document": what, "tex_hash": sha256_text(tex)}
    return count_result(contract_problems(tex, style), evidence, "meets the style contract")


def content_invariant(inp: CheckInput) -> CheckResult:
    """The same report in two styles has the same numbers, equations, text and annex results."""
    first, second = inp.style(), inp.style("second_style")
    sources = inp.sources()
    tex_a, tex_b = render(sources, first), render(sources, second)
    diffs = invariant.differences(invariant.content(tex_a, first), invariant.content(tex_b, second))
    evidence = {
        **inp.evidence(first),
        "second_style": {
            "name": second.name,
            "version": second.version,
            "hash": second.source_hash,
            "lock": inp.style_lock("second_style"),
        },
        "tex_hashes": [sha256_text(tex_a), sha256_text(tex_b)],
    }
    return count_result(diffs, evidence, "same content in both styles")


def reproducible(inp: CheckInput) -> CheckResult:
    """Two builds of the same report give the same .tex and the same PDF, byte for byte."""
    style = inp.style()
    sources = inp.sources()
    tex_a, tex_b = render(sources, style), render(sources, style)
    with tempfile.TemporaryDirectory(prefix="c5t-build-") as tmp:
        pdf_a = sha256_file(compile_pdf(tex_a, style, Path(tmp) / "a"))
        pdf_b = sha256_file(compile_pdf(tex_b, style, Path(tmp) / "b"))
    evidence = {
        **inp.evidence(style),
        "tool": {"name": style.build.engine, "version": engine_version(style)},
        "source_date_epoch": style.build.source_date_epoch,
        "tex_hashes": [sha256_text(tex_a), sha256_text(tex_b)],
        "pdf_hashes": [pdf_a, pdf_b],
    }
    problems = []
    if tex_a != tex_b:
        problems.append("the rendered .tex differs between two runs")
    if pdf_a != pdf_b:
        problems.append("the PDF differs between two builds (hash unstable)")
    return count_result(problems, evidence, "same .tex and PDF hash in two builds")


def style_parity(inp: CheckInput) -> CheckResult:
    """The new document looks like the locked reference (class, packages, preamble, annex)."""
    style = inp.style()
    if not inp.has("reference_tex"):
        raise BadInputError("input needs 'reference_tex'")
    reference = inp.path("reference_tex")
    tex, what = _tex(inp, style)
    new = parity.fingerprint(tex, style.parity_ignore)
    old = parity.fingerprint(reference.read_text("utf-8"), style.parity_ignore)
    lock = inp.lock(reference)
    evidence = {
        **inp.evidence(style),
        "document": what,
        "reference_file": reference.name,
        "reference_lock": lock,
    }
    return count_result(
        parity.differences(new, old), evidence, "looks the same as the reference", lock
    )
