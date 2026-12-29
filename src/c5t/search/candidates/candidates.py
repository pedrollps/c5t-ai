"""Stable candidate schema shared by discovery adapters and the Paper handoff.

This module is deliberately small and stdlib-only. It does not know what a paper
is, cannot approve one, and never imports the core or another pack.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

__all__ = [
    "Candidate",
    "CandidateError",
    "dedupe",
    "parse_candidates",
    "to_json",
    "to_toml",
    "validate_candidates",
]

_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_ARXIV = re.compile(r"^\d{4}\.\d{4,5}(?:v\d+)?$")


class CandidateError(ValueError):
    """A candidate file or one candidate is not acceptable."""


@dataclass(frozen=True, slots=True)
class Candidate:
    source: str
    source_id: str
    doi: str | None = None
    arxiv_id: str | None = None
    title: str = ""
    authors: tuple[str, ...] = ()
    year: int | None = None
    url: str = ""
    rank: int = 1
    query: str = ""
    retrieved_at: str = ""
    metadata_source: str = ""
    verified: bool = False
    unresolved: bool = False

    def __post_init__(self) -> None:
        if self.doi is not None:
            object.__setattr__(self, "doi", normalize_doi(self.doi))
        if self.arxiv_id is not None:
            object.__setattr__(self, "arxiv_id", normalize_arxiv(self.arxiv_id))


def _text(value: object, field: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise CandidateError(f"{field} must be a string")
    text = value.strip()
    if required and not text:
        raise CandidateError(f"{field} must not be empty")
    return text


def _optional(value: object, field: str) -> str | None:
    if value is None:
        return None
    return _text(value, field) or None


_ARXIV_URL = re.compile(r"^(?:https?://)?(?:www\.)?arxiv\.org/(?:abs|pdf)/([^?#]+)", re.IGNORECASE)
_DOI_URL = re.compile(r"^(?:https?://)?(?:dx\.)?doi\.org/(.+)$", re.IGNORECASE)


def normalize_arxiv(value: str) -> str:
    text = value.strip()
    match = _ARXIV_URL.match(text)
    if match:
        text = match.group(1)
    text = text.removeprefix("arxiv:").removesuffix(".pdf")
    text = re.sub(r"v\d+$", "", text, flags=re.IGNORECASE)
    if not _ARXIV.match(text):
        raise CandidateError(f"malformed arXiv id: {value!r}")
    return text


def normalize_doi(value: str) -> str:
    text = value.strip()
    match = _DOI_URL.match(text)
    if match:
        text = match.group(1)
    text = text.removeprefix("doi:").lower()
    if not _DOI.match(text):
        raise CandidateError(f"malformed DOI: {value!r}")
    return text


def _candidate_ids(raw: Mapping[str, object], index: int) -> tuple[str | None, str | None]:
    doi = _optional(raw.get("doi"), "doi")
    if doi is not None:
        doi = normalize_doi(doi)
    arxiv_id = _optional(raw.get("arxiv_id"), "arxiv_id")
    if arxiv_id is not None:
        arxiv_id = normalize_arxiv(arxiv_id)
    if doi is not None and not _DOI.match(doi):
        raise CandidateError(f"candidate {index}: doi is malformed")
    if arxiv_id is not None and not _ARXIV.match(arxiv_id):
        raise CandidateError(f"candidate {index}: arxiv_id is malformed")
    return doi, arxiv_id


def _publication(raw: Mapping[str, object], index: int) -> tuple[list[str], int | None]:
    authors_raw = raw.get("authors", [])
    if not isinstance(authors_raw, list) or not all(isinstance(x, str) for x in authors_raw):
        raise CandidateError(f"candidate {index}: authors must be a list of strings")
    year = raw.get("year")
    if year is not None and (isinstance(year, bool) or not isinstance(year, int)):
        raise CandidateError(f"candidate {index}: year must be an int or null")
    return authors_raw, year


def _candidate(raw: Mapping[str, object], index: int) -> Candidate:
    source = _text(raw.get("source"), "source", required=True)
    source_id = _text(raw.get("source_id"), "source_id", required=True)
    doi, arxiv_id = _candidate_ids(raw, index)
    title = _text(raw.get("title", ""), "title")
    authors_raw, year = _publication(raw, index)
    url = _text(raw.get("url", ""), "url")
    if url and not url.startswith("https://"):
        raise CandidateError(f"candidate {index}: url must be https")
    rank = raw.get("rank", 1)
    if isinstance(rank, bool) or not isinstance(rank, int) or rank < 1:
        raise CandidateError(f"candidate {index}: rank must be an int >= 1")
    flags = {}
    for name in ("verified", "unresolved"):
        flag = raw.get(name, False)
        if not isinstance(flag, bool):
            raise CandidateError(f"candidate {index}: {name} must be a bool")
        flags[name] = flag
    return Candidate(
        source=source,
        source_id=source_id,
        doi=doi,
        arxiv_id=arxiv_id,
        title=title,
        authors=tuple(authors_raw),
        year=year,
        url=url,
        rank=rank,
        query=_text(raw.get("query", ""), "query"),
        retrieved_at=_text(raw.get("retrieved_at", ""), "retrieved_at"),
        metadata_source=_text(raw.get("metadata_source", ""), "metadata_source"),
        **flags,
    )


def _from_mapping(raw: object) -> list[Candidate]:
    if not isinstance(raw, Mapping):
        raise CandidateError("candidate document must be an object")
    entries = raw.get("candidates")
    if not isinstance(entries, list):
        raise CandidateError("candidate document needs a candidates list")
    return [
        _candidate(entry, index)
        for index, entry in enumerate(entries)
        if isinstance(entry, Mapping)
    ]


def _infers_seed(line: str) -> Candidate:
    if "arxiv.org/" in line:
        value = normalize_arxiv(line)
        return Candidate("arxiv", value, arxiv_id=value)
    if "doi.org/" in line:
        value = normalize_doi(line)
        return Candidate("doi", value, doi=value)
    if line.startswith("arxiv:"):
        value = line[6:].strip()
        if not _ARXIV.match(value):
            raise CandidateError(f"malformed arXiv seed: {line!r}")
        value = normalize_arxiv(value)
        return Candidate("arxiv", value, arxiv_id=value)
    if line.startswith("doi:"):
        value = line[4:].strip()
        if not _DOI.match(value):
            raise CandidateError(f"malformed DOI seed: {line!r}")
        value = normalize_doi(value)
        return Candidate("doi", value, doi=value)
    if _DOI.match(line):
        value = normalize_doi(line)
        return Candidate("doi", value, doi=value)
    if _ARXIV.match(line):
        value = normalize_arxiv(line)
        return Candidate("arxiv", value, arxiv_id=value)
    raise CandidateError(f"cannot classify seed: {line!r}")


def _parse_json(raw: str) -> list[Candidate]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CandidateError(f"invalid JSON: {exc}") from exc
    if isinstance(parsed, list):
        return [_candidate(item, i) for i, item in enumerate(parsed) if isinstance(item, Mapping)]
    return _from_mapping(parsed)


def parse_candidates(path: str | Path) -> list[Candidate]:
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise CandidateError(f"cannot read {target}: {exc}") from exc
    suffix = target.suffix.lower()
    if suffix == ".toml":
        try:
            return _from_mapping(tomllib.loads(raw))
        except tomllib.TOMLDecodeError as exc:
            raise CandidateError(f"invalid TOML: {exc}") from exc
    if suffix == ".json":
        return _parse_json(raw)
    if suffix not in {".txt", ".seed"}:
        raise CandidateError("candidate file must be .toml, .json, .txt or .seed")
    seeds = [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return [_infers_seed(line) for line in seeds]


def _key(candidate: Candidate) -> tuple[str, str] | tuple[str, str]:
    if candidate.doi:
        return ("doi", normalize_doi(candidate.doi))
    if candidate.arxiv_id:
        return ("arxiv", normalize_arxiv(candidate.arxiv_id))
    return ("source", f"{candidate.source.lower()}:{candidate.source_id.lower()}")


def dedupe(candidates: Iterable[Candidate]) -> list[Candidate]:
    chosen: dict[tuple[str, str], Candidate] = {}
    order: list[tuple[str, str]] = []
    for candidate in candidates:
        key = _key(candidate)
        current = chosen.get(key)
        if current is None:
            chosen[key] = candidate
            order.append(key)
        elif candidate.rank < current.rank:
            chosen[key] = candidate
    return [chosen[key] for key in order]


def validate_candidates(candidates: Iterable[Candidate]) -> None:
    for index, candidate in enumerate(candidates):
        _candidate({**asdict(candidate), "authors": list(candidate.authors)}, index)


def to_json(candidates: Iterable[Candidate]) -> str:
    return (
        json.dumps([asdict(candidate) for candidate in candidates], indent=2, sort_keys=True) + "\n"
    )


def to_toml(candidates: Iterable[Candidate]) -> str:
    """Render candidates as a ``[[candidates]]`` document that ``parse_candidates`` reads."""
    out: list[str] = []
    for candidate in candidates:
        out.append("[[candidates]]")
        for name, value in asdict(candidate).items():
            if value is None:
                continue  # TOML has no null; absent means None
            if isinstance(value, bool):
                out.append(f"{name} = {str(value).lower()}")
            elif isinstance(value, int):
                out.append(f"{name} = {value}")
            else:  # str or list[str]: JSON string syntax is valid TOML basic-string syntax
                out.append(f"{name} = {json.dumps(value, ensure_ascii=False)}")
        out.append("")
    return "\n".join(out)
