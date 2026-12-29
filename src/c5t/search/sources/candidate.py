"""The candidate record and the identifier normalizers used for dedupe."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_DOI_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi:",
)
_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_ARXIV_DOI_RE = re.compile(r"^10\.48550/arxiv\.(.+)$")
_ARXIV_URL_RE = re.compile(r"^https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/(.+?)(?:\.pdf)?$")
_ARXIV_NEW_RE = re.compile(r"^\d{4}\.\d{4,5}$")
_ARXIV_OLD_RE = re.compile(r"^[a-z][a-z\-]*(?:\.[a-z]{2})?/\d{7}$", re.IGNORECASE)
_VERSION_RE = re.compile(r"v\d+$")


def normalize_doi(raw: str | None) -> str | None:
    """Return a bare lowercase DOI, or None when the value is not a DOI."""
    if not raw:
        return None
    text = raw.strip()
    lowered = text.lower()
    for prefix in _DOI_PREFIXES:
        if lowered.startswith(prefix):
            text = text[len(prefix) :]
            break
    doi = text.strip().lower()
    return doi if _DOI_RE.match(doi) else None


def normalize_arxiv_id(raw: str | None) -> str | None:
    """Return an arXiv id without version or URL ("2101.00001", "hep-th/9901001")."""
    if not raw:
        return None
    text = raw.strip()
    match = _ARXIV_URL_RE.match(text)
    if match:
        text = match.group(1)
    if text.lower().startswith("arxiv:"):
        text = text[len("arxiv:") :]
    text = _VERSION_RE.sub("", text)
    if _ARXIV_NEW_RE.match(text) or _ARXIV_OLD_RE.match(text):
        return text.lower() if "/" in text else text
    return None


def arxiv_id_from_doi(doi: str | None) -> str | None:
    """arXiv's own DataCite DOIs (10.48550/arXiv.X) point at the arXiv id X."""
    if not doi:
        return None
    match = _ARXIV_DOI_RE.match(doi)
    return normalize_arxiv_id(match.group(1)) if match else None


def title_key(title: str | None) -> str | None:
    """Accent-free, casefolded, alphanumeric-only title, for fuzzy-free matching."""
    if not title:
        return None
    decomposed = unicodedata.normalize("NFKD", title)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    words = re.findall(r"[a-z0-9]+", ascii_only.casefold())
    return " ".join(words) or None


@dataclass
class Candidate:
    """One search hit. It is a lead for a person to check, not a source."""

    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    openalex_id: str | None = None
    s2_id: str | None = None
    venue: str | None = None
    url: str | None = None
    pdf_url: str | None = None
    found_by: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.doi = normalize_doi(self.doi)
        self.arxiv_id = normalize_arxiv_id(self.arxiv_id) or arxiv_id_from_doi(self.doi)
        if self.doi and arxiv_id_from_doi(self.doi):
            self.doi = None
        self.title = " ".join(self.title.split())

    @property
    def key(self) -> str:
        """Stable id: DOI first, then arXiv, then the source's own id, then the title."""
        if self.doi:
            return f"doi:{self.doi}"
        if self.arxiv_id:
            return f"arxiv:{self.arxiv_id}"
        if self.openalex_id:
            return f"openalex:{self.openalex_id}"
        if self.s2_id:
            return f"s2:{self.s2_id}"
        return f"title:{title_key(self.title) or ''}|{self.year or ''}"

    def match_keys(self) -> set[str]:
        """Every identifier this candidate can be matched on."""
        keys = set()
        if self.doi:
            keys.add(f"doi:{self.doi}")
        if self.arxiv_id:
            keys.add(f"arxiv:{self.arxiv_id}")
        if self.openalex_id:
            keys.add(f"openalex:{self.openalex_id}")
        if self.s2_id:
            keys.add(f"s2:{self.s2_id}")
        tkey = title_key(self.title)
        if tkey and self.year:
            keys.add(f"title:{tkey}|{self.year}")
        return keys
