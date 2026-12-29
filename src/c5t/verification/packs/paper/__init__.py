"""Deterministic paper intake over the c5t-common contract.

v0.1a is intake and provenance only: fetch or copy one TeX source, hash it,
extract its equation labels, and append a row to an append-only ledger. No
model is called, no preview is rendered, and nothing is symbolically parsed —
those are v0.2/v0.3 (see the README).
"""

from .citations import CitationIssue, check_eq, check_eq_ledger
from .eprint import EprintError, FetchedSource, extract_tex, fetch_eprint
from .sources import (
    SOURCE_KINDS,
    SourceExistsError,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    extract_labels,
    now_utc,
    safe_paper_id,
    sha256_text,
)

__all__ = [
    "SOURCE_KINDS",
    "CitationIssue",
    "EprintError",
    "FetchedSource",
    "SourceExistsError",
    "SourceRecord",
    "SourceStore",
    "SourceStoreError",
    "check_eq",
    "check_eq_ledger",
    "extract_labels",
    "extract_tex",
    "fetch_eprint",
    "now_utc",
    "safe_paper_id",
    "sha256_text",
]

__version__ = "0.1.0a1"
