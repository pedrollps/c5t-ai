"""Drop candidates the project already has, by reading the Paper's ``sources.toml``.

The Paper owns that ledger; this only reads it (no import of the Paper, ADR-0038). A
``[[source]]`` block matches a candidate by its ``id`` (``arxiv:<id>`` / ``doi:<doi>``, the
Paper's batch ids) or by its ``title`` compared case- and punctuation-insensitively.
"""

from __future__ import annotations

import contextlib
import re
import tomllib
from collections.abc import Iterable
from pathlib import Path

from .candidates import Candidate, CandidateError, normalize_arxiv, normalize_doi

__all__ = ["drop_known", "norm_title"]

_NORMALIZE = {"arxiv": normalize_arxiv, "doi": normalize_doi}


def norm_title(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _known(path: Path) -> tuple[set[tuple[str, str]], set[str]]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise CandidateError(f"cannot read {path}: {exc}") from exc
    blocks = data.get("source", [])
    if not isinstance(blocks, list):
        raise CandidateError(f"{path}: [[source]] must be an array of tables")
    ids: set[tuple[str, str]] = set()
    titles: set[str] = set()
    for block in blocks:
        if not isinstance(block, dict):
            continue
        kind, _, value = str(block.get("id", "")).partition(":")
        if kind in _NORMALIZE:
            with contextlib.suppress(CandidateError):  # a malformed ledger id matches nothing
                ids.add((kind, _NORMALIZE[kind](value)))
        title = block.get("title")
        if isinstance(title, str) and norm_title(title):
            titles.add(norm_title(title))
    return ids, titles


def drop_known(candidates: Iterable[Candidate], sources: str | Path) -> list[Candidate]:
    """Candidates whose DOI, arXiv id or normalized title is not already in ``sources``."""
    ids, titles = _known(Path(sources))
    return [
        c
        for c in candidates
        if not {("doi", c.doi), ("arxiv", c.arxiv_id)} & ids and norm_title(c.title) not in titles
    ]
