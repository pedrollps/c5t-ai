"""``candidate -> PDF -> ledger`` with provenance checked before anything is recorded.

A search candidate is a claim, never a source. :func:`ingest_verified_pdf` writes a
``local_pdf`` ledger row only after every check passes, in this order: the candidate
is marked ``verified``, its ``provider`` is one of :data:`PROVIDERS`, the title (and
DOI or arXiv id) agree with the provider's own metadata, the PDF path stays inside
the allowed source root without a symlink, and the PDF's sha256 equals the digest
the caller expects. Any failure raises :class:`ProvenanceError` before the store is
touched, so no ledger entry exists.

Nothing is downloaded here except metadata through an injectable ``opener``; the
PDF is a local file the user supplied (``user_supplied_pdf``); its metadata is still
checked through Crossref.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path

from . import doi as doi_module
from . import pdf
from . import search as search_module
from .sources import (
    EquationRecord,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    now_utc,
    sha256_bytes,
)

__all__ = [
    "PROVIDERS",
    "ProvenanceError",
    "check_equation_provenance",
    "ingest_verified_pdf",
]

PROVIDERS = frozenset({"crossref", "arxiv", "user_supplied_pdf"})

_SHA256 = re.compile(r"[0-9a-f]{64}")


class ProvenanceError(ValueError):
    """A candidate, its metadata, its PDF or an equation's ledger linkage failed verification."""


def _norm_title(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text.casefold()).split())


def _arxiv_title(candidate, opener):
    arxiv_id = candidate.get("arxiv_id")
    if not isinstance(arxiv_id, str) or not arxiv_id:
        raise ProvenanceError("provider arxiv needs candidate arxiv_id")
    hits = search_module.search_arxiv(f"id:{arxiv_id}", limit=1, opener=opener)
    if not hits or hits[0].source_id.split("v")[0] != arxiv_id.split("v")[0]:
        raise ProvenanceError(f"arXiv has no entry for {arxiv_id!r}")
    found_title = hits[0].title
    return found_title


def _check_metadata(candidate: Mapping[str, object], provider: str, opener: object) -> None:
    title = candidate.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ProvenanceError("candidate has no title to verify")
    try:
        if provider == "arxiv":
            found_title = _arxiv_title(candidate, opener)
        else:  # crossref and user_supplied_pdf both verify metadata through Crossref
            doi = candidate.get("doi")
            if not isinstance(doi, str) or not doi:
                raise ProvenanceError(f"provider {provider} needs candidate doi")
            meta = doi_module.resolve_doi(doi, opener=opener)  # type: ignore[arg-type]
            if meta.doi.lower() != doi.lower():
                raise ProvenanceError(f"DOI mismatch: candidate {doi!r}, Crossref {meta.doi!r}")
            found_title = meta.title
    except (doi_module.DoiError, search_module.SearchError) as exc:
        raise ProvenanceError(f"metadata check failed: {exc}") from exc
    if _norm_title(found_title) != _norm_title(title):
        raise ProvenanceError(f"title mismatch: candidate {title!r}, {provider} {found_title!r}")


def _contained_pdf(pdf_file: Path, allowed_root: Path) -> Path:
    """``pdf_file`` if it is a regular file under ``allowed_root`` with no symlink on the way."""
    root = Path(os.path.abspath(allowed_root))
    path = Path(os.path.abspath(root / pdf_file))  # absolute pdf_file replaces root
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        raise ProvenanceError(f"{pdf_file} escapes the source root {allowed_root}") from None
    if not parts:
        raise ProvenanceError(f"{pdf_file} is the source root, not a file")
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ProvenanceError(f"{current} is a symlink; refusing")
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise ProvenanceError(f"{pdf_file} is not a regular file inside {allowed_root}")
    return path


def _check_candidate(candidate, provider, expected_sha256, opener):
    if candidate.get("verified") is not True:
        raise ProvenanceError("candidate is not verified; a candidate is not a source")
    if provider not in PROVIDERS:
        raise ProvenanceError(f"provider must be one of {sorted(PROVIDERS)}, got {provider!r}")
    if not _SHA256.fullmatch(expected_sha256 or ""):
        raise ProvenanceError("expected_sha256 must be lowercase sha256 hex")
    _check_metadata(candidate, provider, opener)


def _verified_pdf_bytes(pdf_file, allowed_root, expected_sha256):
    path = _contained_pdf(pdf_file, allowed_root)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ProvenanceError(f"cannot read {path}: {exc}") from exc
    if sha256_bytes(raw) != expected_sha256:
        raise ProvenanceError(f"sha256 mismatch for {path}: expected {expected_sha256}")
    return raw


def ingest_verified_pdf(
    root: Path,
    *,
    candidate: Mapping[str, object],
    pdf_file: Path,
    allowed_root: Path,
    expected_sha256: str,
    provider: str | None,
    page: int = 1,
    source_id: str | None = None,
    opener: Callable[..., object] | None = None,
) -> SourceRecord:
    """Verify ``candidate`` and ``pdf_file``, then append a ``local_pdf`` row to ``root``."""
    _check_candidate(candidate, provider, expected_sha256, opener)

    raw = _verified_pdf_bytes(pdf_file, allowed_root, expected_sha256)

    ident = candidate.get("doi") if provider != "arxiv" else candidate.get("arxiv_id")
    source_id = source_id or f"{'arxiv' if provider == 'arxiv' else 'doi'}:{ident}"
    store = SourceStore(root)
    if source_id in store.ids():
        raise ProvenanceError(f"source {source_id!r} is already recorded")
    try:
        inspected = pdf.inspect_pdf(raw)
        kept, kept_page = pdf.kept_pdf(raw, page)
        render = pdf.render_page(kept, kept_page, max_pages=pdf.MAX_PAGES)
        record = SourceRecord(
            id=source_id,
            kind="local_pdf",
            title=str(candidate["title"]).strip(),
            added_at=now_utc(),
            page_count=inspected.page_count,
            page=page,
            pdf_sha256=sha256_bytes(kept),
            png_sha256=render.sha256,
            pdf_path=store.relative_path(store.paper_dir(source_id) / "source.pdf"),
            png_path=store.relative_path(store.paper_dir(source_id) / f"page-{page}.png"),
            provider=provider,
            cut_from_sha256=None if kept is inspected.raw else inspected.sha256,
        )
    except (pdf.PdfError, ValueError) as exc:
        raise ProvenanceError(str(exc)) from exc
    # Everything verified and the row is valid: only now touch the store.
    store.store_pdf(source_id, kept)
    store.store_png(source_id, page, render.raw)
    store.append(record)
    return record


def check_equation_provenance(record: EquationRecord, store: SourceStore) -> None:
    """Prove ``record`` is the ledger's entry for its id and agrees with its source.

    Ledger linkage only, offline: the stored files are re-hashed by
    :func:`c5t.verification.packs.paper.verify.verify_equation`.

    Raises:
        ProvenanceError: The id is not in the ledger, ``record`` differs from the
            recorded entry, or the source, page or digests disagree.
        SourceStoreError: The ledger itself is unreadable.
    """
    store.read()  # a broken [[source]] block is an unreadable ledger, not a missing id
    recorded = next((r for r in store.read_equations() if r.id == record.id), None)
    if recorded is None:
        raise ProvenanceError(f"equation {record.id!r} is not in {store.path}")
    if recorded != record:
        raise ProvenanceError(f"equation {record.id!r} differs from the entry in {store.path}")
    try:
        store.check_equation_source(record)
    except SourceStoreError as exc:
        raise ProvenanceError(str(exc)) from exc
