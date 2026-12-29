"""Tests for contract.py and parity.py on hand-made documents."""

from __future__ import annotations

from c5t.verification.packs.writing import parity
from c5t.verification.packs.writing.contract import contract_problems, packages
from c5t.verification.packs.writing.report import load_sources, render
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import FIXTURE

STYLE = load_style("builtin:standin")
GOOD = render(load_sources(FIXTURE / "report.toml"), STYLE)


def test_rendered_report_meets_contract() -> None:
    assert contract_problems(GOOD, STYLE) == []


def test_each_rule_reports() -> None:
    bad = (
        GOOD.replace("[11pt,a4paper]{article}", "{report}")
        .replace("\\usepackage{booktabs}\n", "")
        .replace("[hidelinks]{hyperref}", "{hyperref}")
        .replace("\\section{Method}", "\\section{Approach}")
        .replace("\\caption*{Anexo A}", "\\caption*{Annex}")
        .replace("\\newcommand{\\reportrevision}{Rev 0.1}", "")
        .replace("\\label{tab:summary}", "")
    )
    problems = contract_problems(bad, STYLE)
    joined = " | ".join(problems)
    for expected in (
        "document class report",
        "class options",
        "booktabs missing",
        "hyperref options",
        "'Method' missing",
        "annex with caption",
        "metadata revision",
        "table 1 has no label",
    ):
        assert expected in joined, expected


def test_sections_out_of_order_and_no_class() -> None:
    swapped = GOOD.replace("\\section{Introduction}", "\\section{TMP}").replace(
        "\\section{Conclusion}", "\\section{Introduction}"
    )
    assert any("Conclusion" in p for p in contract_problems(swapped, STYLE))
    assert contract_problems("hello", STYLE)[0] == "no \\documentclass"


def test_figure_without_caption() -> None:
    tex = GOOD.replace(
        "\\end{document}", "\\begin{figure}x\\label{f}\\end{figure}\n\\end{document}"
    )
    assert contract_problems(tex, STYLE) == ["figure 1 has no caption"]


def test_packages_parse_lists() -> None:
    assert packages("\\usepackage[a, b]{x,y} % \\usepackage{z}") == {
        "x": ("a", "b"),
        "y": ("a", "b"),
    }


def test_parity_same_and_different() -> None:
    same = parity.differences(parity.fingerprint(GOOD), parity.fingerprint(GOOD))
    assert same == []
    other = GOOD.replace("margin=2.5cm", "margin=2cm").replace("\\maketitle\n", "")
    diffs = parity.differences(parity.fingerprint(other), parity.fingerprint(GOOD))
    assert any(d.startswith("packages: removed") for d in diffs)
    assert "maketitle: True -> False" in diffs
    ignored = parity.fingerprint(other, ("geometry",))
    assert not any(
        d.startswith("packages")
        for d in parity.differences(ignored, parity.fingerprint(GOOD, ("geometry",)))
    )
    assert parity.fingerprint("no document")["annex_caption"] is None
