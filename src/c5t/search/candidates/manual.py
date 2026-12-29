"""Manual import: take only what the human already saw in Perplexity.

The input is a pasted answer, a list of links, or a seed file. Nothing here talks
to the network, reads a cookie or invents metadata: a URL without a DOI/arXiv id
becomes a ``web`` candidate flagged ``unresolved``, never a source.
"""

from __future__ import annotations

import datetime as dt
import re

from .candidates import Candidate, CandidateError, normalize_arxiv, normalize_doi
from .perplexity import extract_ids

__all__ = ["manual_candidates"]

_URL = re.compile(r"https?://[^\s<>\"'()\[\]{}]+", re.IGNORECASE)
_BARE_ARXIV = re.compile(r"(?<![\w.])(\d{4}\.\d{4,5})(v\d+)?(?![\w.])")
_BARE_DOI = re.compile(r"(?<![\w/])(10\.\d{4,9}/[^\s<>\"'()\[\]{}]+)", re.IGNORECASE)
_MAX_TEXT = 2_000_000


def _clean_url(url: str) -> str:
    return url.rstrip(".,;:!?'\")]}")


def _seen(seen: set[str], key: str) -> bool:
    lowered = key.lower()
    if lowered in seen:
        return True
    seen.add(lowered)
    return False


def _add(
    out: list[Candidate],
    seen: set[str],
    *,
    url: str,
    rank: int,
    query: str,
    retrieved_at: str,
) -> bool:
    doi, arxiv_id = extract_ids(url)
    if doi is not None:
        source, identifier = "doi", doi
    elif arxiv_id is not None:
        source, identifier = "arxiv", arxiv_id
    else:
        source, identifier = "web", url
    key = identifier.lower() if source == "web" else identifier
    if _seen(seen, f"{source}:{key}"):
        return False
    out.append(
        Candidate(
            source=source,
            source_id=identifier,
            doi=doi,
            arxiv_id=arxiv_id if source == "arxiv" else None,
            url=url,
            rank=rank,
            query=query,
            retrieved_at=retrieved_at,
            metadata_source="manual",
            unresolved=source == "web",
        )
    )
    return True


def _manual_events(text: str) -> list[tuple[int, str, str]]:
    events: list[tuple[int, str, str]] = []
    for match in _URL.finditer(text):
        url = _clean_url(match.group(0))
        if url.lower().startswith("https://"):
            events.append((match.start(), "url", url))
    for match in _BARE_ARXIV.finditer(text):
        events.append((match.start(), "arxiv", match.group(1) + (match.group(2) or "")))
    for match in _BARE_DOI.finditer(text):
        events.append((match.start(), "doi", match.group(1).rstrip(".,;:!?")))
    events.sort(key=lambda item: (item[0], {"url": 0, "doi": 1, "arxiv": 2}[item[1]]))
    return events


def _validate_manual_text(text: str) -> None:
    if not isinstance(text, str):
        raise CandidateError("manual input must be text")
    if len(text) > _MAX_TEXT:
        raise CandidateError(f"manual input exceeds {_MAX_TEXT} characters")


def _manual_identifier(kind: str, value: str) -> tuple[str, str] | None:
    if kind == "arxiv":
        identifier = normalize_arxiv(value)
        url = f"https://arxiv.org/abs/{identifier}"
    else:
        try:
            identifier = normalize_doi(value)
        except CandidateError:
            return None
        url = f"https://doi.org/{identifier}"
    return identifier, url


def manual_candidates(
    text: str,
    *,
    query: str = "",
    retrieved_at: str | None = None,
) -> list[Candidate]:
    """Extract candidates from a pasted Perplexity answer or a seed list.

    URLs are the primary source; bare arXiv/DOI ids are accepted too. Titles are
    deliberately left empty: this function does not scrape or guess. The order is
    the order in the pasted text.
    """
    _validate_manual_text(text)
    stamp = retrieved_at or dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    out: list[Candidate] = []
    seen: set[str] = set()
    for _, kind, value in _manual_events(text):
        rank = len(out) + 1
        if kind == "url":
            _add(out, seen, url=value, rank=rank, query=query, retrieved_at=stamp)
            continue
        resolved = _manual_identifier(kind, value)
        if resolved is None:
            continue
        identifier, url = resolved
        if _seen(seen, f"{kind}:{identifier}"):
            continue
        out.append(
            Candidate(
                source=kind,
                source_id=identifier,
                arxiv_id=identifier if kind == "arxiv" else None,
                doi=identifier if kind == "doi" else None,
                url=url,
                rank=rank,
                query=query,
                retrieved_at=stamp,
                metadata_source="manual",
            )
        )
    if not out:
        raise CandidateError("no arXiv id, DOI or https URL found in the input")
    return out
