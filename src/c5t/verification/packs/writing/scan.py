"""Reads body sources for hand-typed numbers, unfinished-work markers and display equations."""

from __future__ import annotations

import re
from dataclasses import dataclass

from c5t.verification.packs.writing.latex import macro_pattern, strip_comments

DISPLAY_ENVS = ("equation", "equation*", "align", "align*", "gather", "gather*")
_ENV_RE = re.compile(
    r"\\begin\{(" + "|".join(re.escape(e) for e in DISPLAY_ENVS) + r")\}(.*?)\\end\{\1\}"
    r"|\\\[(.*?)\\\]",
    re.DOTALL,
)
_ANCHOR_RE = re.compile(r"%\s*EQ:\s*([A-Za-z0-9_.:-]+)\s*$")
_OPT_ARG_RE = re.compile(r"(\\[A-Za-z]+\*?)\[[^\]]*\]")
_NUMBER_RE = re.compile(r"(?<![\w\\])(\d+(?:[.,]\d+)?)(?!\w)")
_LABEL_RE = macro_pattern("label")


@dataclass(frozen=True)
class Finding:
    line: int
    text: str


@dataclass(frozen=True)
class Equation:
    line: int
    anchor: str | None
    body: str


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def normalize_equation(body: str) -> str:
    """Compare equations by their LaTeX without spaces, labels or end punctuation."""
    without_label = _LABEL_RE.sub("", body)
    return re.sub(r"\s+", "", without_label).rstrip(".,;")


def equations(tex: str) -> list[Equation]:
    """Display equations, each with the ``% EQ: id`` anchor on the line just above, if any."""
    lines = tex.splitlines()
    found: list[Equation] = []
    for match in _ENV_RE.finditer(tex):
        line = _line_of(tex, match.start())
        above = lines[line - 2] if line >= 2 else ""
        anchor = _ANCHOR_RE.search(above)
        body = match.group(2) if match.group(2) is not None else match.group(3)
        found.append(Equation(line, anchor.group(1) if anchor else None, body))
    return found


def _blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def prose_only(tex: str, ignore_macros: tuple[str, ...]) -> str:
    """The body with comments, display equations, optional args and ignored macro args
    blanked out (line numbers kept), so what's left is text a reader sees as typed."""
    text = strip_comments(tex)
    text = _ENV_RE.sub(_blank, text)
    text = _OPT_ARG_RE.sub(lambda m: m.group(1) + " " * (len(m.group(0)) - len(m.group(1))), text)
    for name in ignore_macros:
        text = macro_pattern(name).sub(_blank, text)
    return re.sub(r"\\(begin|end)\{[^}]*\}", _blank, text)


def hand_numbers(tex: str, ignore_macros: tuple[str, ...], allow_below: int) -> list[Finding]:
    """Numbers typed in the text: anything with a decimal part, or an integer >= allow_below."""
    text = prose_only(tex, ignore_macros)
    found = []
    for match in _NUMBER_RE.finditer(text):
        token = match.group(1)
        if any(sep in token for sep in ".,") or int(token) >= allow_below:
            found.append(Finding(_line_of(text, match.start()), token))
    return found


def markers(tex: str, words: tuple[str, ...]) -> list[Finding]:
    r"""Unfinished-work markers anywhere, comments included, plus ``\todo``."""
    if not words:
        return []
    pattern = re.compile(r"\\todo\b|\b(?:" + "|".join(re.escape(w) for w in words) + r")\b")
    return [Finding(_line_of(tex, m.start()), m.group(0)) for m in pattern.finditer(tex)]
