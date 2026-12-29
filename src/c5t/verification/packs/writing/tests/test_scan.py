"""Tests for scan.py: hand numbers, markers, equations."""

from __future__ import annotations

from c5t.verification.packs.writing.scan import equations, hand_numbers, markers, normalize_equation

IGNORE = ("label", "ref", "fromreceipt", "includegraphics")


def tokens(tex: str, allow: int = 10) -> list[str]:
    return [f.text for f in hand_numbers(tex, IGNORE, allow)]


def test_numbers_found_and_skipped() -> None:
    assert tokens("tau is 1.0 s and v is 0,623") == ["1.0", "0,623"]
    assert tokens("we used 3 runs and 42 samples") == ["42"]
    assert tokens("c5t and FX-2ND and 10ms") == []
    assert tokens(r"\includegraphics[width=0.8\linewidth]{fig2.pdf} \label{eq:1}") == []
    assert tokens(r"value \fromreceipt{RC-1} % 3.14 in a comment") == []
    assert tokens(r"\begin{equation} a = 0.5 \end{equation} ok") == []
    assert tokens("inline $\\tau = 2.5$ math", allow=0) == ["2.5"]


def test_number_lines() -> None:
    found = hand_numbers("a\nb 12.5\n", (), 10)
    assert [(f.line, f.text) for f in found] == [(2, "12.5")]


def test_markers() -> None:
    found = markers("ok\n% TODO later\nTBD and \\todo{x} but TODOS", ("TODO", "TBD"))
    assert [(f.line, f.text) for f in found] == [(2, "TODO"), (3, "TBD"), (3, "\\todo")]
    assert markers("TODO", ()) == []


def test_equations_and_anchors() -> None:
    tex = "% EQ: one\n\\begin{equation}\n a = b \\label{e}\n\\end{equation}\n\\[ c = d \\]\n"
    found = equations(tex)
    assert [(e.line, e.anchor) for e in found] == [(2, "one"), (5, None)]
    assert normalize_equation(found[0].body) == "a=b"
    assert normalize_equation(" x = y. ") == "x=y"
