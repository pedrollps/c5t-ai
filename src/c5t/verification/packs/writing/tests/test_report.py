"""Tests for report.py: spec, receipt numbers, rendering."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from c5t.verification.packs.writing.invariant import ANNEX_MARK
from c5t.verification.packs.writing.report import load_report, load_sources, receipt_value, render
from c5t.verification.packs.writing.result import BadInputError, RenderError
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import FIXTURE

STYLE = load_style("builtin:standin")


def test_render_matches_frozen_reference() -> None:
    tex = render(load_sources(FIXTURE / "report.toml"), STYLE)
    assert tex == (FIXTURE / "reference" / "standin.tex").read_text("utf-8")
    assert "\\receiptvalue{RC-VTAU}{0.632}{}" in tex
    assert "\\receiptvalue{MSD-OS}{72.9}{\\,\\%}" in tex


def test_second_style_writes_decimal_comma() -> None:
    second = load_style(FIXTURE / "styles" / "second-standin.toml")
    tex = render(load_sources(FIXTURE / "report.toml"), second)
    assert "\\receiptvalue{RC-A}{0{,}99005}{}" in tex
    assert tex == (FIXTURE / "reference" / "second.tex").read_text("utf-8")


def test_receipt_value_rules() -> None:
    receipts = load_sources(FIXTURE / "report.toml").receipts
    with pytest.raises(RenderError, match="no receipt value"):
        receipt_value("MSD-ENERGY", receipts)
    tau = next(r for r in receipts if r.claim_id == "RC-TAU")
    with pytest.raises(RenderError, match="disagree"):
        receipt_value("RC-TAU", [tau, dataclasses.replace(tau, value="2.000")])
    with pytest.raises(RenderError, match="did not PASS"):
        receipt_value("RC-TAU", [dataclasses.replace(tau, verdict="SKIPPED")])


def test_missing_metadata(fx: Path) -> None:
    spec = fx / "report.toml"
    spec.write_text(spec.read_text("utf-8").replace("author = ", "x = "), encoding="utf-8")
    with pytest.raises(RenderError, match="author"):
        render(load_sources(spec), STYLE)


def test_bad_specs(fx: Path) -> None:
    broken = fx / "broken.toml"
    broken.write_text("[metadata]\n", encoding="utf-8")
    with pytest.raises(BadInputError, match="report spec"):
        load_report(broken)
    spec = load_report(fx / "report.toml")
    (fx / "body" / "method.tex").unlink()
    with pytest.raises(BadInputError, match="section file"):
        spec.sources()


def test_no_annex_and_no_equations(fx: Path) -> None:
    spec = fx / "report.toml"
    text = spec.read_text("utf-8").replace("annex = true", "annex = false")
    spec.write_text(text.replace('equations = "equations.toml"\n', ""), encoding="utf-8")
    sources = load_sources(spec)
    assert sources.spec.equations_path is None
    assert ANNEX_MARK not in render(sources, STYLE)
