"""Tests for invariant.py: content extracted from renders in two styles."""

from __future__ import annotations

from c5t.verification.packs.writing import invariant
from c5t.verification.packs.writing.report import load_sources, render
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import FIXTURE

STANDIN = load_style("builtin:standin")
SECOND = load_style(FIXTURE / "styles" / "second-standin.toml")
SOURCES = load_sources(FIXTURE / "report.toml")


def test_two_styles_same_content() -> None:
    a = invariant.content(render(SOURCES, STANDIN), STANDIN)
    b = invariant.content(render(SOURCES, SECOND), SECOND)
    assert invariant.differences(a, b) == []
    assert ("RC-A", "0.99005", "") in a["values"]
    assert ("MSD-OS", "72.9", "\\%") in a["values"]
    assert len(a["equations"]) == 4
    assert a["annex"][-1] == ("MSD-ENERGY", "HYPOTHESIS")


def test_rounding_style_differs() -> None:
    rounds = load_style(FIXTURE / "mutants" / "styles" / "rounds.toml")
    a = invariant.content(render(SOURCES, STANDIN), STANDIN)
    b = invariant.content(render(SOURCES, rounds), rounds)
    diffs = invariant.differences(a, b)
    assert "values: ('RC-A', '0.99005', '') != ('RC-A', '1.0', '')" in diffs


def test_changed_text_and_missing_annex() -> None:
    tex = render(SOURCES, STANDIN)
    a = invariant.content(tex, STANDIN)
    b = invariant.content(
        tex.replace("behave as", "act like").split(invariant.ANNEX_MARK)[0], STANDIN
    )
    assert invariant.differences(a, b) == ["annex differs", "text differs"]
