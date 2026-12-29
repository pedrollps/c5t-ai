"""Write and read candidates.toml.

The standard library reads TOML (tomllib) but does not write it. The file has a fixed,
flat shape (strings, ints, lists of strings), so a tiny writer covers it. If the
existing search pack on the PC already writes candidates.toml, use that writer instead.
"""

from __future__ import annotations

import os
import tempfile
import tomllib
from dataclasses import asdict
from pathlib import Path

from c5t.core.replace import replace

from .candidate import Candidate

SCHEMA = "c5t.search.candidates/1"
_FIELD_ORDER = (
    "key",
    "title",
    "authors",
    "year",
    "doi",
    "arxiv_id",
    "openalex_id",
    "s2_id",
    "venue",
    "url",
    "pdf_url",
    "found_by",
)


def _quote(text: str) -> str:
    out = []
    for ch in text:
        if ch in ('"', "\\"):
            out.append("\\" + ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _value(value: object) -> str:
    if isinstance(value, bool):
        raise TypeError("booleans are not part of candidates.toml")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, list):
        return "[" + ", ".join(_quote(str(item)) for item in value) + "]"
    raise TypeError(f"unsupported value: {value!r}")


def render(candidates: list[Candidate], query: str) -> str:
    """The candidates.toml text, in a stable order (same input, same bytes)."""
    lines = [
        "# Written by c5t search. Candidates are leads, never sources or verdicts.",
        f"schema = {_quote(SCHEMA)}",
        f"query = {_quote(query)}",
        "",
    ]
    for cand in candidates:
        row = asdict(cand) | {"key": cand.key}
        lines.append("[[candidate]]")
        for name in _FIELD_ORDER:
            value = row[name]
            if value not in (None, "", []):
                lines.append(f"{name} = {_value(value)}")
        lines.append("")
    return "\n".join(lines)


def write(path: Path, candidates: list[Candidate], query: str) -> str:
    """Write atomically and return the text written."""
    text = render(candidates, query)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".candidates-", dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    replace(tmp, path)
    return text


def read(path: Path) -> tuple[str, list[Candidate]]:
    """Return (query, candidates). Fails on a file with another schema."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    if data.get("schema") != SCHEMA:
        raise ValueError(f"not a {SCHEMA} file: {path}")
    candidates = []
    for row in data.get("candidate", []):
        row = {k: v for k, v in row.items() if k != "key"}
        candidates.append(Candidate(**row))
    return str(data.get("query", "")), candidates
