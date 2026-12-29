"""Escapes text for LaTeX, finds macro arguments, and writes and reads numbers in a style."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, Decimal

from c5t.verification.packs.writing.style import NumberStyle

_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^]")
_COMMENT_RE = re.compile(r"(?<!\\)%.*$", re.MULTILINE)


def escape(text: str) -> str:
    """Escape plain text so LaTeX prints it as written."""
    return _ESCAPE_RE.sub(lambda m: _ESCAPES[m.group(0)], text)


def strip_comments(tex: str) -> str:
    """Drop ``%`` comments (not ``\\%``), keeping the line breaks."""
    return _COMMENT_RE.sub("", tex)


def macro_pattern(name: str) -> re.Pattern[str]:
    r"""``\name*[opt]{arg}`` with one level of braces inside ``arg``."""
    return re.compile(r"\\" + re.escape(name) + r"\*?(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}")


def macro_args(tex: str, name: str) -> list[str]:
    return macro_pattern(name).findall(tex)


def format_number(value: str, style: NumberStyle) -> str:
    """Write a receipt value with the style's separators (and rounding, if it asks)."""
    number = Decimal(value)
    if style.max_decimals is not None:
        number = number.quantize(Decimal(1).scaleb(-style.max_decimals), ROUND_HALF_EVEN)
    sign = "-" if number < 0 else ""
    whole, _, frac = format(abs(number), "f").partition(".")
    if style.thousands_separator:
        groups = [whole[max(i - 3, 0) : i] for i in range(len(whole), 0, -3)]
        whole = style.thousands_separator.join(reversed(groups))
    text = sign + whole
    if frac:
        text += ("{,}" if style.decimal_separator == "," else ".") + frac
    return text


def parse_number(text: str, style: NumberStyle) -> Decimal:
    """Read back a number written by :func:`format_number` with the same style."""
    cleaned = text
    if style.thousands_separator:
        cleaned = cleaned.replace(style.thousands_separator, "")
    cleaned = cleaned.replace("{,}", ".") if style.decimal_separator == "," else cleaned
    return Decimal(cleaned)


def format_unit(unit: str, style: NumberStyle) -> str:
    """Unit text after a number: nothing for a pure number, escaped text otherwise."""
    if unit in ("", "1"):
        return ""
    return style.unit_separator + escape(unit)
