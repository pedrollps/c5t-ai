"""Tests for latex.py: escaping, comments, macro args and numbers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from c5t.verification.packs.writing.latex import (
    escape,
    format_number,
    format_unit,
    macro_args,
    parse_number,
    strip_comments,
)
from c5t.verification.packs.writing.style import NumberStyle

DOT = NumberStyle()
COMMA = NumberStyle(decimal_separator=",", thousands_separator="\\,")


def test_escape_specials() -> None:
    assert escape("50 % & $x_1$ {a} ~^\\") == (
        r"50 \% \& \$x\_1\$ \{a\} \textasciitilde{}\textasciicircum{}\textbackslash{}"
    )


def test_strip_comments_keeps_escaped_percent() -> None:
    assert strip_comments("a 5\\% b % note\nc") == "a 5\\% b \nc"


def test_macro_args_nested_and_optional() -> None:
    tex = r"\section{A {b}} \section*[s]{C} \label{x}"
    assert macro_args(tex, "section") == ["A {b}", "C"]


@pytest.mark.parametrize(
    ("value", "style", "expected"),
    [
        ("0.632", DOT, "0.632"),
        ("0.632", COMMA, "0{,}632"),
        ("12345.5", COMMA, "12\\,345{,}5"),
        ("-1.25", DOT, "-1.25"),
        ("10", DOT, "10"),
        ("0.99005", NumberStyle(max_decimals=1), "1.0"),
    ],
)
def test_format_number(value: str, style: NumberStyle, expected: str) -> None:
    assert format_number(value, style) == expected


@pytest.mark.parametrize("value", ["0.632", "12345.50", "-3", "1.000"])
def test_number_round_trip(value: str) -> None:
    for style in (DOT, COMMA):
        assert str(parse_number(format_number(value, style), style)) == str(Decimal(value))


def test_format_unit() -> None:
    assert format_unit("1", DOT) == ""
    assert format_unit("", DOT) == ""
    assert format_unit("%", DOT) == "\\,\\%"
    assert format_unit("rad/s", NumberStyle(unit_separator="~")) == "~rad/s"
