"""Reads the one line at the top of a .py or .rs file that says what the file is for.

The line is the first line of the module docstring, or a `#` comment at the very top (after
a `#!` line or an encoding line). An empty `__init__.py` needs no line. Nothing is guessed:
a file without a line is reported, never given one. A Rust file says its job in a `//!` line
at the very top.
"""

from __future__ import annotations

import ast
import inspect
import io
import re
import tokenize
from pathlib import Path

ENCODING = re.compile(r"^#.*coding[:=]")
MAX_LEN = 120
TOO_VAGUE = re.compile(r"^(todo|tbd|fixme|module|utils?|helpers?|stuff|misc)\.?$", re.IGNORECASE)


class NoPurpose(ValueError):
    """The file has no line saying its job, or the line can't be used."""


def _skip_header(lines: list[str]) -> list[str]:
    rest = list(lines)
    if rest and rest[0].startswith("#!"):
        rest.pop(0)
    if rest and ENCODING.match(rest[0]):
        rest.pop(0)
    return rest


SKIP = {tokenize.ENCODING, tokenize.NL, tokenize.COMMENT}
ENDS = {tokenize.NEWLINE, tokenize.ENDMARKER}


def _quick_docstring(text: str) -> str | None:
    """The docstring read from the first tokens only, or None when it isn't plainly one.

    Only a statement made of string literals alone counts; anything else (an f-string, a
    call on the string, a parenthesis, a token error) returns None and the whole file is
    parsed as before, so the answer is always the one ``ast.get_docstring`` gives.
    """
    parts: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type in SKIP and (not parts or tok.type == tokenize.COMMENT):
                continue
            if tok.type == tokenize.STRING:
                parts.append(tok.string)
                continue
            break
        else:
            return None
    except (tokenize.TokenError, SyntaxError):
        return None
    if not parts or tok.type not in ENDS:
        return None
    value = ast.literal_eval(" ".join(parts))
    return inspect.cleandoc(value) if isinstance(value, str) else None


def _from_docstring(text: str) -> str | None:
    quick = _quick_docstring(text)
    if quick:
        return quick.strip().splitlines()[0].strip()
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        raise NoPurpose(f"not valid Python ({exc.msg}, line {exc.lineno})") from exc
    doc = ast.get_docstring(tree, clean=True)
    if not doc or not tree.body or not isinstance(tree.body[0], ast.Expr):
        return None
    return doc.strip().splitlines()[0].strip()


def _from_comment(lines: list[str]) -> str | None:
    if lines and lines[0].startswith("#"):
        return lines[0].lstrip("#").strip() or None
    return None


def _from_rust(text: str) -> str | None:
    first = next((line for line in text.splitlines() if line.strip()), "")
    return first.removeprefix("//!").strip() or None if first.startswith("//!") else None


def _check(line: str | None, missing: str) -> str:
    if not line:
        raise NoPurpose(missing)
    if TOO_VAGUE.match(line):
        raise NoPurpose(f"the first line says too little: {line!r}")
    if len(line) > MAX_LEN:
        raise NoPurpose(f"the first line is over {MAX_LEN} characters")
    return line


def read(path: Path) -> str:
    """The file's job line; raises NoPurpose when there is none or it is unusable."""
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".rs":
        if not text.strip():
            raise NoPurpose("empty file")
        return _check(_from_rust(text), "no first line saying the file's job (//! line)")
    if not text.strip():
        if path.name == "__init__.py":
            return ""
        raise NoPurpose("empty file")
    lines = _skip_header(text.splitlines())
    line = _from_comment(lines) or _from_docstring(text)
    return _check(line, "no first line saying the file's job (docstring or # comment)")
