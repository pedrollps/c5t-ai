"""Import papers and read symbol tables."""

from __future__ import annotations

import json
import re
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

from c5t.verification.packs.common import validate_symbol

from . import batch, books, equations, pdf
from . import doi as doi_module
from . import eprint as eprint_module
from .cli_shared import _SPEC_KEYS, EXIT_OK, _fail
from .sources import (
    SourceExistsError,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    SymbolEntry,
    extract_labels,
    now_utc,
    safe_paper_id,
    sha256_bytes,
)


def _title_from(tex: str) -> str | None:
    """Best-effort title from a TeX title command, for title-less adds.

    The pattern is built from ``re.escape`` rather than written as a literal:
    a single backslash before ``t`` would be read as a tab, and the escaping
    that makes a TeX command is the sort of thing that should not be retyped.
    """
    pattern = re.escape(chr(92) + "title") + r"\s*" + re.escape("{") + r"([^{}]*?)}"
    match = re.search(pattern, tex, re.DOTALL)
    if match is None:
        return None
    title = " ".join(match.group(1).split())
    return title or None


def _record(
    source_id: str,
    *,
    kind: str,
    title: str,
    tex_text: str,
    tex_sha256: str,
    tex_path: str,
) -> SourceRecord:
    """Build the ledger row for one TeX-bearing ingested paper.

    ``tex_sha256`` is supplied by the caller because the digest is over the
    bytes that were received, never over ``tex_text``: normalising line endings
    for parsing must not rewrite what the hash claims was ingested.
    """
    return SourceRecord(
        id=source_id,
        kind=kind,
        title=title,
        tex_sha256=tex_sha256,
        tex_path=tex_path,
        added_at=now_utc(),
        labels=tuple(extract_labels(tex_text)),
    )


def _add_pdf(
    store: SourceStore,
    *,
    source_id: str,
    pdf_file: Path,
    page: int,
    title: str | None,
) -> SourceRecord:
    """Ingest a local PDF: read once, hash the bytes, render the page whole.

    The bytes are read once and everything downstream is derived from that one
    buffer, so the digest, the stored file and the render all describe the same
    artifacts. The PDF is stored before the block is appended, and the block is
    what makes it findable: a render without a ledger entry would be a file no
    verifier is looking for.
    """
    try:
        raw = pdf_file.read_bytes()
    except OSError as exc:
        raise SourceStoreError(f"cannot read {pdf_file}: {exc}") from exc

    inspected = pdf.inspect_pdf(raw)
    kept, kept_page = pdf.kept_pdf(raw, page)
    render = pdf.render_page(kept, kept_page, max_pages=pdf.MAX_PAGES)

    stored_pdf = store.store_pdf(source_id, kept)
    stored_png = store.store_png(source_id, page, render.raw)

    return SourceRecord(
        id=source_id,
        kind="local_pdf",
        title=title or pdf.pdf_title(raw) or f"{source_id} (pdf page {page})",
        added_at=now_utc(),
        page_count=inspected.page_count,
        page=page,
        pdf_sha256=sha256_bytes(kept),
        png_sha256=render.sha256,
        pdf_path=store.relative_path(stored_pdf),
        png_path=store.relative_path(stored_png),
        cut_from_sha256=None if kept is inspected.raw else inspected.sha256,
    )


def _validate_add_options(tex_file, arxiv_id, pdf_file, page):
    given = [tex_file is not None, arxiv_id is not None, pdf_file is not None]
    if sum(given) != 1:
        return _fail("give exactly one of --tex, --arxiv or --pdf")
    if pdf_file is not None and page is None:
        return _fail("--pdf needs --page N or --number N")
    if pdf_file is None and page is not None:
        return _fail("--page only applies to --pdf")
    return None


def _save_pdf(root, store, source_id, pdf_file, page, title):
    if not (page is not None):
        raise AssertionError("validated inputs missing or invalid")
    try:
        record = _add_pdf(store, source_id=source_id, pdf_file=pdf_file, page=page, title=title)
        store.append(record)
        books.remember(source_id, pdf_file)
    except (SourceStoreError, pdf.PdfError) as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"cannot write under {root}: {exc}")
    _print_pdf_added(record)
    return EXIT_OK


def _print_tex_record(record, member_name):
    print(f"added {record.id}")
    print(f"  kind:   {record.kind}")
    print(f"  title:  {record.title}")
    print(f"  tex:    {record.tex_path}")
    print(f"  sha256: {record.tex_sha256}")
    if member_name is not None:
        print(f"  member: {member_name}")
    print(f"  labels: {len(record.labels)}")


def _save_tex(root, store, source_id, tex_file, arxiv_id, opener, title):
    member_name: str | None = None
    if tex_file is not None:
        try:
            # One read, two consumers: the bytes feed the digest untouched, the
            # decoded text feeds parsing and storage. Hashing the text would
            # make a CRLF checkout and an LF download indistinguishable.
            raw_tex_bytes = tex_file.read_bytes()
        except OSError as exc:
            return _fail(f"cannot read {tex_file}: {exc}")
        tex_text = eprint_module.decode_tex(raw_tex_bytes)
        digest_source = raw_tex_bytes
        source_kind = "local_tex"
    else:
        if not (arxiv_id is not None):
            raise AssertionError("validated inputs missing or invalid")
        try:
            body = eprint_module.fetch_eprint(arxiv_id, opener=opener)
            fetched = eprint_module.extract_tex(body, arxiv_id)
        except (eprint_module.EprintError, OSError) as exc:
            return _fail(str(exc))
        tex_text, member_name = fetched.tex_text, fetched.member_name
        # The artifact is the body as served — the tar for an archive, the
        # plain file otherwise. That is what a reviewer would re-download.
        digest_source = body
        source_kind = "arxiv"

    resolved_title = title or _title_from(tex_text) or f"{source_id} (untitled)"

    try:
        stored = store.store_tex(source_id, tex_text)
        record = _record(
            source_id,
            kind=source_kind,
            title=resolved_title,
            tex_text=tex_text,
            tex_sha256=sha256_bytes(digest_source),
            tex_path=store.relative_tex_path(stored),
        )
        store.append(record)
    except SourceStoreError as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"cannot write under {root}: {exc}")

    _print_tex_record(record, member_name)
    return EXIT_OK


def _recall_book(pdf_file, source_id):
    from .cli import _is_tty

    pdf_file = pdf_file or books.recall(source_id)
    if pdf_file is None and _is_tty(sys.stdin):  # asked for once, then remembered
        pdf_file = books.choose(source_id)
    return pdf_file


def _store_source(root, source_id, pdf_file, page, title, tex_file, arxiv_id, opener):
    store = SourceStore(root)
    try:
        if source_id in store.ids():
            raise SourceExistsError(f"source {source_id!r} is already recorded in {store.path}")
    except SourceStoreError as exc:
        return _fail(str(exc))

    if pdf_file is not None:
        return _save_pdf(root, store, source_id, pdf_file, page, title)

    return _save_tex(root, store, source_id, tex_file, arxiv_id, opener, title)


def run_add(
    root: Path,
    *,
    source_id: str,
    tex_file: Path | None = None,
    arxiv_id: str | None = None,
    pdf_file: Path | None = None,
    page: int | None = None,
    title: str | None = None,
    number: str | None = None,
    opener: Callable[..., object] | None = None,
) -> int:
    """Implement ``add``; returns the process exit code.

    Exactly one of ``tex_file``, ``arxiv_id`` and ``pdf_file`` must be given, and
    ``--page`` belongs to the PDF shape alone. The store is consulted *before*
    anything is downloaded, read or rendered, so a duplicate id costs neither a
    network round-trip nor a stray directory.
    """
    if number is not None and tex_file is None and arxiv_id is None:
        if page is not None:
            return _fail("give --page or --number, not both")
        pdf_file = _recall_book(pdf_file, source_id)
        if pdf_file is None:
            return _fail(f"no PDF is remembered for {source_id!r}; give --pdf")
        try:
            page = pdf.find_equation(pdf_file.read_bytes(), number).page
        except (pdf.PdfError, OSError) as exc:
            return _fail(str(exc))
    problem = _validate_add_options(tex_file, arxiv_id, pdf_file, page)
    if problem is not None:
        return problem

    return _store_source(root, source_id, pdf_file, page, title, tex_file, arxiv_id, opener)


def run_fetch(
    root: Path,
    *,
    list_file: Path,
    opener: Callable[..., object] | None = None,
    skip_unresolved: bool = False,
) -> int:
    """Implement ``fetch --from``: arXiv entries via ``run_add``, DOIs as candidates.

    The whole list is validated first. A DOI is resolved
    to metadata and stored as ``<root>/candidates/<id>.json``: never a ledger
    source, so a human still runs ``add`` / ``approve``. A failed DOI writes
    nothing and is exit 2. Already-recorded or already-candidate ids are skipped.
    """
    try:
        text = list_file.read_text(encoding="utf-8")
        suffix = list_file.suffix.lower()
        skipped: list[str] = []
        entries = batch.parse_list(
            text,
            toml=suffix == ".toml",
            json_doc=suffix == ".json",
            skipped=skipped,
            skip_unresolved=skip_unresolved,
        )
    except (OSError, UnicodeDecodeError, batch.ListError, doi_module.DoiError) as exc:
        return _fail(f"cannot use {list_file}: {exc}")
    for item in skipped:
        print(f"skipped unresolved {item}")
    try:
        recorded = SourceStore(root).ids()
    except SourceStoreError as exc:
        return _fail(str(exc))
    failed = 0
    for entry in entries:
        if entry.source_id in recorded:
            print(f"skipped {entry.source_id} (already recorded)")
        elif entry.kind == "doi":
            failed += _fetch_doi(root, entry.value, opener)
        elif run_add(root, source_id=entry.source_id, arxiv_id=entry.value, opener=opener):
            failed += 1
    if failed:
        return _fail(f"{failed} entr{'y' if failed == 1 else 'ies'} failed")
    return EXIT_OK


def _fetch_doi(
    root: Path,
    doi: str,
    opener: Callable[..., object] | None,
) -> int:
    """Resolve one DOI into a candidate file; return 1 on failure, else 0."""
    target = root / "candidates" / f"{safe_paper_id(f'doi:{doi}')}.json"
    if target.exists():
        print(f"skipped doi:{doi} (candidate exists)")
        return 0
    try:
        meta = doi_module.resolve_doi(doi, opener=opener)
        record = {
            "id": f"doi:{doi}",
            "title": meta.title,
            "authors": list(meta.authors),
            "year": meta.year,
            "metadata_source": "crossref",
            "status": "candidate: not a source; a human must obtain the paper, add and approve it",
        }
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (doi_module.DoiError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"candidate doi:{doi}: {meta.title} ({meta.year})")
    return 0


def _print_pdf_added(record: SourceRecord) -> None:
    """Report a PDF ingest with the numbers a reviewer will quote."""
    print(f"added {record.id}")
    print(f"  kind:    {record.kind}")
    print(f"  title:   {record.title}")
    print(f"  pdf:     {record.pdf_path}")
    print(f"  sha256:  {record.pdf_sha256}")
    print(f"  page:    {record.page} of {record.page_count}")
    if record.cut_from_sha256 is not None:
        print(f"  stored:  page {record.page} alone (over {pdf.WHOLE_MAX_PAGES} pages)")
        print(f"  whole:   sha256 {record.cut_from_sha256}")
    print(f"  render:  {record.png_path}")
    print(f"  png256:  {record.png_sha256}")


# ---- symbol table ----------------------------------------------------------


def _symbols_path(root: Path, source_id: str) -> Path:
    """``<root>/papers/<safe-id>/symbols.toml`` — the paper's symbol table."""
    return SourceStore(root).paper_dir(source_id) / "symbols.toml"


def _collect_spec(table, path, index, specs, entry):
    given = [key for key in _SPEC_KEYS if key in table]
    if given:
        # All or none: a domain or assumption set is never defaulted.
        if len(given) != len(_SPEC_KEYS):
            raise SourceStoreError(
                f"{path}: symbol #{index} must give all of ident, domain, assumptions "
                f"or none (has {', '.join(given)})"
            )
        spec = {"domain": table["domain"], "assumptions": table["assumptions"]}
        errors = validate_symbol(table["ident"], spec)
        if errors:
            raise SourceStoreError(f"{path}: symbol #{index}: {'; '.join(errors)}")
        idents = [s["ident"] for s in specs.values()]
        if table["ident"] in idents:
            raise SourceStoreError(f"{path}: ident {table['ident']!r} is used twice")
        specs[entry.name] = {
            "ident": table["ident"],
            "domain": [float(v) for v in table["domain"]],
            "assumptions": list(table["assumptions"]),
        }


def _read_symbol_tables(path):
    raw = path.read_bytes()
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SourceStoreError(f"{path} is not valid TOML: {exc}") from exc

    unknown = sorted(set(data) - {"symbol"})
    if unknown:
        raise SourceStoreError(f"{path} has unknown top-level key(s): {', '.join(unknown)}")
    raw_entries = data.get("symbol", [])
    if not isinstance(raw_entries, list):
        raise SourceStoreError(f"{path}: 'symbol' must be an array of tables")
    return raw, raw_entries


def _load_symbols(root: Path, source_id: str) -> tuple[equations.SymbolTable, bytes]:
    """Read and validate a paper's symbol table; return it with its exact bytes.

    The raw bytes are returned alongside the parsed table because the receipt
    hashes what was approved, not a re-rendering of it: a table that was
    reformatted — even a CRLF file read back as LF text — is a different artifact.

    Raises:
        SourceStoreError: The file is missing or malformed.
        equations.EquationError: A unit is invalid or an offset unit.
    """
    path = _symbols_path(root, source_id)
    if not path.is_file():
        raise SourceStoreError(
            f"{path} is missing; a paper needs its symbol table before an equation "
            "can be checked or approved"
        )
    raw, raw_entries = _read_symbol_tables(path)

    entries: list[tuple[str, str, str]] = []
    specs: dict[str, dict[str, object]] = {}
    for index, table in enumerate(raw_entries):
        if not isinstance(table, dict):
            raise SourceStoreError(f"{path}: symbol #{index} is not a table")
        expected = {"name", "unit", "description"}
        missing = sorted(expected - set(table))
        if missing:
            raise SourceStoreError(f"{path}: symbol #{index} is missing {', '.join(missing)}")
        unknown_keys = sorted(set(table) - expected - set(_SPEC_KEYS))
        if unknown_keys:
            raise SourceStoreError(
                f"{path}: symbol #{index} has unknown key(s) {', '.join(unknown_keys)}"
            )
        entry = SymbolEntry(
            name=table["name"], unit=table["unit"], description=table["description"]
        )
        entries.append((entry.name, entry.unit, entry.description))
        _collect_spec(table, path, index, specs, entry)

    return equations.SymbolTable(entries, specs), raw


# ---- equation --------------------------------------------------------------
