"""``c5t-paper`` — deterministic paper intake and equation locking.

The verbs, all local-first:

``add``
    Ingest one paper. Three shapes are accepted and the shape decides the
    source's kind:

    * ``--tex``: a ``.tex`` file, copied and hashed as raw bytes (v0.1a);
    * ``--arxiv``: an e-print, fetched through an injectable opener (v0.1a);
    * ``--pdf --page N``: a local PDF, stored whole and rendered whole as one
      page PNG (v0.1b). No OCR, no crop: the render is the visual evidence.

``equation``
    Parse one LaTeX equation into its canonical SymPy form and record it as a
    *pending* description, bound to a PDF source's page and to the paper's symbol
    table. Nothing is appended to ``sources.toml`` yet: an equation enters the
    ledger only when it is approved. ``--bbox`` (v0.2b) adds an optional region
    crop of that page; ``approve`` re-renders it and binds its hash.

``crop``
    Render one page region deterministically and print its JSON evidence record
    (renderer, versions, doc/crop sha256, page, bbox, scale, PNG size).

``approve``
    The human action. Prints the page render, the LaTeX, the canonical form and
    the symbols/units, then requires a terminal: the approver must type the first
    8 hex characters of the canonical form's sha256. A non-TTY stdin (an agent, a
    pipe, CI) is refused. Only then is an append-only receipt written and the
    locked ``[[equation]]`` block appended to the ledger. Before the prompt it writes
    (and, on a real terminal, opens) the equation view: paper | formula as parsed |
    symbol mapping | tagged code (``--bindings``). A formula it cannot draw is refused.

``review``
    The same four-column view for a locked, verified equation, at any time (for
    instance once the code exists). It signs nothing.

``verify-receipt``
    Recompute every hash an approval claims and fail closed on any disagreement.

``verify-ledger``
    Compare the ledger with its Base B copy at ``merge-base main HEAD``: appends
    are fine, an edited block needs a receipt that covers the edit. The base is
    derived, never passed: there is no ``--base``.

``list``
    Print what the ledger holds, in ledger order.

``zotero``
    List a local Zotero library's items, read-only, with each stored PDF's path,
    sha256 and page count, ready for ``add --pdf``.

Exit codes: 0 success/PASS, 1 a verification concluded FAIL, 2 a usage or input
error, 3 a verification that could not reach a verdict (INDETERMINATE). Nothing
here reaches the network unless ``--arxiv`` is used, and that call goes through
:func:`c5t.verification.packs.paper.eprint.fetch_eprint`, whose opener is injectable.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import namedtuple
from collections.abc import Callable, Sequence
from pathlib import Path

from . import compare, equations, marker, pdf, receipts, view, zotero
from .cli_reports import _add_equation_inputs as _add_equation_inputs
from .cli_reports import _add_output_commands as _add_output_commands
from .cli_reports import _add_paper_inputs as _add_paper_inputs
from .cli_reports import _add_review_commands as _add_review_commands
from .cli_reports import _add_verification_commands as _add_verification_commands
from .cli_reports import _export_symbols as _export_symbols
from .cli_reports import _extract_target as _extract_target
from .cli_reports import _verified_equation as _verified_equation
from .cli_reports import build_equation_spec as build_equation_spec
from .cli_reports import build_parser as build_parser
from .cli_reports import run_export_spec as run_export_spec
from .cli_reports import run_list as run_list
from .cli_reports import run_review as run_review
from .cli_reports import run_verify_ledger as run_verify_ledger
from .cli_reports import run_verify_receipt as run_verify_receipt
from .cli_shared import _SPEC_KEYS as _SPEC_KEYS
from .cli_shared import AGENT_ENV_MARKERS as AGENT_ENV_MARKERS
from .cli_shared import CONFIRM_HEX_CHARS as CONFIRM_HEX_CHARS
from .cli_shared import EXIT_ERROR as EXIT_ERROR
from .cli_shared import EXIT_FAIL as EXIT_FAIL
from .cli_shared import EXIT_INDETERMINATE as EXIT_INDETERMINATE
from .cli_shared import EXIT_OK as EXIT_OK
from .cli_shared import RESERVED_IDENTS as RESERVED_IDENTS
from .cli_shared import _exit_for as _exit_for
from .cli_shared import _fail as _fail
from .cli_shared import _is_tty as _is_tty
from .cli_sources import _add_pdf as _add_pdf
from .cli_sources import _collect_spec as _collect_spec
from .cli_sources import _fetch_doi as _fetch_doi
from .cli_sources import _load_symbols as _load_symbols
from .cli_sources import _print_pdf_added as _print_pdf_added
from .cli_sources import _print_tex_record as _print_tex_record
from .cli_sources import _read_symbol_tables as _read_symbol_tables
from .cli_sources import _recall_book as _recall_book
from .cli_sources import _record as _record
from .cli_sources import _save_pdf as _save_pdf
from .cli_sources import _save_tex as _save_tex
from .cli_sources import _store_source as _store_source
from .cli_sources import _symbols_path as _symbols_path
from .cli_sources import _title_from as _title_from
from .cli_sources import _validate_add_options as _validate_add_options
from .cli_sources import run_add as run_add
from .cli_sources import run_fetch as run_fetch
from .sources import (
    EquationRecord,
    SourceExistsError,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    now_utc,
    sha256_bytes,
    write_atomic,
)

__all__ = [
    "build_equation_spec",
    "build_parser",
    "main",
    "run_add",
    "run_approve",
    "run_crop",
    "run_equation",
    "run_export_spec",
    "run_list",
    "run_verify_ledger",
    "run_verify_receipt",
]


#: Exit code for anything the user can fix (bad id, unreadable file, duplicate).
def _human_only_refusal() -> str | None:
    """Why ``approve`` must refuse before prompting: an agent marker, or no key to sign with."""
    marker_set = next((name for name in AGENT_ENV_MARKERS if os.environ.get(name)), None)
    if marker_set:
        return f"approve is human-only; agent marker {marker_set} is set"
    try:
        receipts.load_key()  # write_receipt signs with it; the packs never create it
    except receipts.ReceiptKeyError as exc:
        return f"cannot sign the receipt: {exc}"
    return None


def _pending_dir(root: Path, source_id: str) -> Path:
    """Where an unapproved equation waits: ``papers/<safe-id>/pending``."""
    return SourceStore(root).paper_dir(source_id) / "pending"


def _pending_path(root: Path, source_id: str, label: str) -> Path:
    """``papers/<safe-id>/pending/<safe-label>.json``."""
    from .sources import safe_paper_id

    return _pending_dir(root, source_id) / f"{safe_paper_id(label)}.json"


def _parse_bbox(text: str) -> tuple[float, float, float, float]:
    """``"x0,y0,x1,y1"`` -> validated floats; refusals are :class:`pdf.PdfError`."""
    try:
        values = [float(part) for part in text.split(",")]
    except ValueError as exc:
        raise pdf.PdfError(f"bbox must be 'x0,y0,x1,y1' numbers, got {text!r}") from exc
    return pdf.validate_bbox(values)


def run_crop(pdf_file: Path, *, page: int, bbox: str, scale: float, out: Path | None) -> int:
    """Implement ``crop``: render one region and print its JSON evidence record."""
    try:
        crop = pdf.render_region(pdf_file.read_bytes(), page, bbox=_parse_bbox(bbox), scale=scale)
        if out is not None:
            write_atomic(out, crop.raw)
    except pdf.PdfError as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"cannot read {pdf_file} or write {out}: {exc}")
    print(json.dumps(crop.to_dict(), sort_keys=True))
    return EXIT_OK


def run_marker_extract(
    pdf_file: Path, *, page: int, artifact: Path | None, command: str, version: str | None
) -> int:
    """Implement ``marker``: print candidate equation text + provenance as JSON.

    Candidates are never approved here; use ``equation`` then ``approve``.
    """
    import shlex

    try:
        record = marker.extract(
            pdf_file,
            page=page,
            artifact=artifact,
            command=tuple(shlex.split(command)) or marker.DEFAULT_COMMAND,
            version=version,
        )
    except marker.MarkerError as exc:
        print(f"c5t-paper: INDETERMINATE: {exc}", file=sys.stderr)
        return EXIT_INDETERMINATE
    except OSError as exc:
        return _fail(f"cannot read input: {exc}")
    print(json.dumps(record, sort_keys=True))
    return EXIT_OK


def _render_crop(root: Path, source: SourceRecord, crop: object) -> pdf.CropRender:
    """Re-render a pending crop from the stored PDF; refuse a malformed one."""
    if not isinstance(crop, dict) or set(crop) != {"bbox", "scale"}:
        raise SourceStoreError(f"pending crop must be {{bbox, scale}}, got {crop!r}")
    raw = (root / str(source.pdf_path)).read_bytes()
    if source.stored_page is None:  # a local_pdf source always has a page
        raise SourceStoreError(f"source {source.id!r} has no page")
    return pdf.render_region(raw, source.stored_page, bbox=crop["bbox"], scale=crop["scale"])


def _publish_pending(
    root, store, source_id, label, identifier, latex, page, form, table, crop, source
):
    payload = {
        "equation_id": identifier,
        "source": source_id,
        "label": label,
        "latex": latex,
        "sympy_srepr": form.srepr,
        "sympy_latex": form.sympy_latex,
        "page": page,
        "free_symbols": list(form.free_symbols),
        "symbols": [list(pair) for pair in table.pairs()],
        "created_at": now_utc(),
    }
    if crop is not None:
        payload["crop"] = {"bbox": list(crop.bbox), "scale": crop.scale}
    target = _pending_path(root, source_id, label)
    text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + chr(10)
    write_atomic(target, text.encode("utf-8"))

    print(f"equation {identifier}")
    print(f"  latex:   {latex}")
    print(f"  srepr:   {form.srepr}")
    print(f"  sympy:   {form.sympy_latex}")
    print(f"  page:    {page} of {source.page_count}")
    print(f"  symbols: {', '.join(form.free_symbols) or '(none)'}")
    if crop is not None:
        print(f"  crop:    bbox {list(crop.bbox)} scale {crop.scale}  sha256 {crop.sha256}")
    print(f"  pending: {store.relative_path(target)}")
    print("  next:    c5t-paper approve --root ... --id ... --label ... --approver NAME")
    return EXIT_OK


def _locate_crop(bbox, number, root, source, source_id, crop_scale):
    box = None if bbox is None else _parse_bbox(bbox)
    if number is not None:
        stored = (root / str(source.pdf_path)).read_bytes()
        spot = pdf.find_equation(stored, number)
        if spot.page != source.stored_page:
            raise pdf.PdfError(f"equation {number} is not on the page of {source_id!r}")
        box = spot.bbox
    crop = None
    if box is not None:
        crop = _render_crop(root, source, {"bbox": list(box), "scale": crop_scale})
    return crop


def _parse_pending(root, store, source_id, label, latex, page, source, bbox, number, crop_scale):
    try:
        form = equations.canonicalise(latex)
        table, _raw = _load_symbols(root, source_id)
        table.check_declares(form.free_symbols)
        crop = _locate_crop(bbox, number, root, source, source_id, crop_scale)
    except (equations.EquationError, SourceStoreError, pdf.PdfError) as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"cannot read the source PDF: {exc}")

    identifier = equations.equation_id(source_id, label)
    try:
        if identifier in store.equation_ids():
            raise SourceExistsError(f"equation {identifier!r} is already in the ledger")
    except SourceStoreError as exc:
        return _fail(str(exc))

    return _publish_pending(
        root, store, source_id, label, identifier, latex, page, form, table, crop, source
    )


def run_equation(
    root: Path,
    *,
    source_id: str,
    label: str,
    latex: str,
    page: int | None,
    bbox: str | None = None,
    crop_scale: float = 2.0,
    number: str | None = None,
) -> int:
    """Implement ``equation``: parse, check against the table, record as pending.

    The equation is written to ``pending/<label>.json`` rather than to the
    ledger. That is the whole gate: ``approve`` reads this file, so an equation
    that was never described cannot be approved, and a pending file that is
    edited between the two steps is caught by ``approve`` re-canonicalising it.
    """
    store = SourceStore(root)
    try:
        source = store.find(source_id)
    except SourceStoreError as exc:
        return _fail(str(exc))
    if source is None:
        return _fail(f"source {source_id!r} is not recorded in {store.path}")
    if source.kind != "local_pdf":
        return _fail(
            f"source {source_id!r} is {source.kind!r}; an equation must belong to a "
            "local_pdf source"
        )
    if page is None and number is not None:
        page = source.page
    if page != source.page:
        return _fail(
            f"--page is {page}, but source {source_id!r} rendered page {source.page}: "
            "an equation must be on the page the reviewer can see"
        )

    return _parse_pending(
        root, store, source_id, label, latex, page, source, bbox, number, crop_scale
    )


def _load_pending(root: Path, source_id: str, label: str) -> dict[str, object]:
    """Read a pending equation, refusing a file that no longer matches itself.

    The pending form is re-canonicalised on load: a file edited between
    ``equation`` and ``approve`` would otherwise let the approval be of a
    description that was never parsed.
    """
    path = _pending_path(root, source_id, label)
    if not path.is_file():
        raise SourceStoreError(f"{path} is missing; run 'equation' first")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceStoreError(f"{path} is not UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SourceStoreError(f"{path}: expected a JSON object")

    stored = payload.get("sympy_srepr")
    latex = payload.get("latex")
    if not isinstance(latex, str) or not isinstance(stored, str):
        raise SourceStoreError(f"{path}: 'latex' and 'sympy_srepr' must be strings")
    form = equations.canonicalise(latex)
    if form.srepr != stored:
        raise SourceStoreError(
            f"{path} no longer matches its own latex; re-run 'equation' to describe it again"
        )
    return payload


# ---- approve ---------------------------------------------------------------


def _typed_refusal(stream: object, canonical: str, crop: str | None) -> str | None:
    """Without a screen to click on, the confirmation is typed; why it is refused, if it is."""
    prompt = f"type the first {CONFIRM_HEX_CHARS} hex characters of the canonical sha256"
    expected = canonical[:CONFIRM_HEX_CHARS]
    if crop is not None:
        prompt += f" and the first {CONFIRM_HEX_CHARS} of the crop sha256"
        expected += " " + crop[:CONFIRM_HEX_CHARS]
    print(f"{prompt} to approve: ", end="", flush=True)
    try:
        answer = stream.readline()  # type: ignore[attr-defined]
    except (OSError, ValueError) as exc:
        return f"cannot read the confirmation: {exc}"
    if not isinstance(answer, str) or answer.strip().lower() != expected:
        return "confirmation does not match the canonical sha256; nothing was approved"
    return None


_Review = namedtuple(
    "_Review",
    "source form table table_bytes pdf_digest png_digest png_path crop identifier view_path",
)


def _render_review(root, identifier, png_path, crop, source, form, table, bindings):
    view_path = view.write_view(
        root / ".pending",
        identifier,
        view.equation_view(
            identifier=identifier,
            image_png=png_path.read_bytes() if crop is None else crop.raw,
            image_caption=f"paper: page {source.page}" + ("" if crop is None else " (crop)"),
            parsed_latex=form.sympy_latex,
            typed_latex=form.latex,
            table=table,
            bindings=bindings,
            target=view.solved_symbol(form.expression),
        ),
    )
    return view_path


def _prepare_review(root, store, source_id, label, bindings):
    source = store.find(source_id)
    if source is None:
        raise SourceStoreError(f"source {source_id!r} is not recorded in {store.path}")
    if source.kind != "local_pdf":
        raise SourceStoreError(
            f"source {source_id!r} is {source.kind!r}; only a local_pdf source "
            "carries a page render to approve"
        )

    pending = _load_pending(root, source_id, label)
    form = equations.canonicalise(str(pending["latex"]))
    table, table_bytes = _load_symbols(root, source_id)
    table.check_declares(form.free_symbols)

    pdf_path = root / str(source.pdf_path)
    png_path = root / str(source.png_path)
    if not pdf_path.is_file() or not png_path.is_file():
        raise SourceStoreError(f"the source's files are missing: {pdf_path} / {png_path}")
    pdf_digest = sha256_bytes(pdf_path.read_bytes())
    png_digest = sha256_bytes(png_path.read_bytes())
    if pdf_digest != source.pdf_sha256:
        raise SourceStoreError(f"{pdf_path} changed since it was ingested")
    if png_digest != source.png_sha256:
        raise SourceStoreError(f"{png_path} changed since it was rendered")
    # Re-rendered from the verified PDF, never read from the pending file.
    crop = _render_crop(root, source, pending["crop"]) if "crop" in pending else None
    identifier = equations.equation_id(source_id, label)
    # Drawn before anything is signed: a formula that cannot be drawn approves nothing.
    view_path = _render_review(root, identifier, png_path, crop, source, form, table, bindings)
    return _Review(
        source,
        form,
        table,
        table_bytes,
        pdf_digest,
        png_digest,
        png_path,
        crop,
        identifier,
        view_path,
    )


def _print_review_source(identifier, note, approver, source, pdf_digest, png_digest):
    print("approve this equation")
    print(f"  id:       {identifier}")
    if note:
        print(f"  note:     {note}")
    print(f"  approver: {approver}")
    print(f"  pdf:      {source.pdf_path}  sha256 {pdf_digest}")
    print(f"  page:     {source.page} of {source.page_count}")
    print(f"  render:   {source.png_path}  sha256 {png_digest}")


def _write_crop_preview(source_id, label, root, crop):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{source_id}.{label}")
    crop_preview = root / ".pending" / f"{safe}.crop.png"
    try:
        crop_preview.parent.mkdir(parents=True, exist_ok=True)
        crop_preview.write_bytes(crop.raw)
    except OSError as exc:
        return _fail(f"cannot write the crop preview: {exc}")
    print(f"  crop:     bbox {list(crop.bbox)} scale {crop.scale}  sha256 {crop.sha256}")
    print(f"  crop png: {crop_preview}  (open it before approving)")
    return None


def _print_review_equation(form, source, table_digest, table, canonical_digest, view_path):
    print(f"  latex:    {form.latex}")
    print(f"  sympy:    {form.srepr}")
    print(f"  display:  {form.sympy_latex}")
    print(f"  table:    {source.pdf_path.rsplit('/', 1)[0]}/symbols.toml  sha256 {table_digest}")
    for name, unit, description in table.entries:
        print(f"    {name}  [{unit}]  dim {table.dimensions[name]}  {description}")
        if name in table.specs:
            spec = table.specs[name]
            print(
                f"      ident {spec['ident']}  domain {spec['domain']}  "
                f"assumptions {spec['assumptions']}"
            )
    print(f"  canonical sha256: {canonical_digest}")
    print(f"  view:     {view_path}  (paper | formula as parsed | mapping | code)")


def _request_confirmation(
    stdin, note, identifier, png_path, crop, source, form, table, canonical_digest, crop_digest
):
    stream = sys.stdin if stdin is None else stdin
    if not _is_tty(stream):
        return _fail("approve needs an interactive terminal on stdin; refusing a non-TTY approval")
    # shortcut: a PTY passes isatty and env can be cleared; the receipt HMAC binds the
    # approval only while the key is out of the agent's reach (see receipts.attest_key_path)
    refusal = _human_only_refusal()
    if refusal:
        return _fail(refusal)
    if _is_tty(sys.stdout):
        approved = compare.ask(
            title=f"{note or identifier}",
            book_png=png_path.read_bytes() if crop is None else crop.raw,
            book_caption=f"o livro, página {source.page}",
            parsed_latex=form.sympy_latex,
            symbols=table.entries,
        )
        if not approved:
            return _fail("the comparison was not confirmed; nothing was approved")
    else:
        refusal = _typed_refusal(stream, canonical_digest, crop_digest)
        if refusal:
            return _fail(refusal)
    return None


def _persist_approval(root, store, source_id, label, approver, review, table_digest, crop_fields):
    approved_at = now_utc()
    payload = equations.receipt_payload(
        equation=review.identifier,
        approver=approver.strip(),
        approved_at=approved_at,
        pdf_sha256=review.pdf_digest,
        page=review.source.page,
        png_sha256=review.png_digest,
        latex=review.form.latex,
        sympy_srepr=review.form.srepr,
        symbols_sha256=table_digest,
        crop=crop_fields,
    )

    try:
        receipt_path = receipts.write_receipt(root, source_id, label, payload)
        receipt_digest = sha256_bytes(receipt_path.read_bytes())
        record = EquationRecord(
            id=review.identifier,
            source=source_id,
            label=label,
            latex=review.form.latex,
            sympy_srepr=review.form.srepr,
            sympy_latex=review.form.sympy_latex,
            page=review.source.page,
            symbols=review.table.pairs(),
            symbols_path=store.relative_path(_symbols_path(root, source_id)),
            symbols_sha256=table_digest,
            pdf_sha256=review.pdf_digest,
            png_sha256=review.png_digest,
            approved_by=approver.strip(),
            approved_at=approved_at,
            receipt_path=store.relative_path(receipt_path),
            receipt_sha256=receipt_digest,
            crop_bbox=None if review.crop is None else review.crop.bbox,
            crop_scale=None if review.crop is None else review.crop.scale,
            crop_sha256=None if review.crop is None else review.crop.sha256,
        )
        store.append_equation(record)
    except (SourceStoreError, receipts.ReceiptError) as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"cannot write under {root}: {exc}")

    print(f"  receipt:  {record.receipt_path}  sha256 {receipt_digest}")
    print(f"locked {review.identifier} in {store.path}")
    return EXIT_OK


def _confirm_and_save(root, store, source_id, label, approver, review, stdin, note):
    table_digest = equations.symbol_table_hash(review.table_bytes)
    canonical_digest = equations.canonical_sha256(review.form.srepr)

    _print_review_source(
        review.identifier, note, approver, review.source, review.pdf_digest, review.png_digest
    )
    crop_fields = None
    crop_digest = None
    if review.crop is not None:
        crop_fields = {
            "crop_bbox": list(review.crop.bbox),
            "crop_scale": review.crop.scale,
            "crop_sha256": review.crop.sha256,
        }
        crop_digest = review.crop.sha256
        problem = _write_crop_preview(source_id, label, root, review.crop)
        if problem is not None:
            return problem
    _print_review_equation(
        review.form, review.source, table_digest, review.table, canonical_digest, review.view_path
    )

    problem = _request_confirmation(
        stdin,
        note,
        review.identifier,
        review.png_path,
        review.crop,
        review.source,
        review.form,
        review.table,
        canonical_digest,
        crop_digest,
    )
    if problem is not None:
        return problem
    return _persist_approval(
        root, store, source_id, label, approver, review, table_digest, crop_fields
    )


def run_approve(
    root: Path,
    *,
    source_id: str,
    label: str,
    approver: str,
    note: str | None = None,
    stdin: object | None = None,
    bindings: Path | None = None,
) -> int:
    """Implement ``approve``: the human action that locks one equation.

    ``stdin`` must be a TTY (``None`` means ``sys.stdin``). At a terminal the answer is a
    click on the comparison screen (:mod:`c5t.verification.packs.paper.compare`). With stdout
    redirected
    there is no screen, and the first :data:`CONFIRM_HEX_CHARS` hex characters of the
    canonical form's sha256 are typed instead. Anything else returns :data:`EXIT_ERROR` and
    writes nothing.

    Everything is recomputed here rather than trusted from the pending file: the
    LaTeX is canonicalised again, the table is re-read and re-hashed, and the PDF
    and render are hashed from disk. The receipt records those digests, so a
    later change to any of them is detectable. The block is appended last, after
    the receipt exists, because the block names the receipt's digest.
    """
    if not isinstance(approver, str) or not approver.strip():
        return _fail("an approver name is required; approval is a human signature")

    store = SourceStore(root)
    try:
        review = _prepare_review(root, store, source_id, label, bindings)
    except (SourceStoreError, equations.EquationError, pdf.PdfError, view.ViewError) as exc:
        return _fail(f"{exc}; nothing was approved")
    except OSError as exc:
        return _fail(f"cannot read the source's files: {exc}")

    return _confirm_and_save(root, store, source_id, label, approver, review, stdin, note)


# ---- verification ----------------------------------------------------------


def _dispatch_import(args, opener):
    if args.command == "add":
        return run_add(
            args.root,
            source_id=args.source_id,
            tex_file=args.tex,
            arxiv_id=args.arxiv_id,
            pdf_file=args.pdf,
            page=args.page,
            title=args.title,
            number=args.number,
            opener=opener,
        )
    if args.command == "fetch":
        return run_fetch(
            args.root,
            list_file=args.list_file,
            opener=opener,
            skip_unresolved=args.skip_unresolved,
        )
    return None


def _dispatch_render(args):
    if args.command == "equation":
        return run_equation(
            args.root,
            source_id=args.source_id,
            label=args.label,
            latex=args.latex,
            page=args.page,
            bbox=args.bbox,
            crop_scale=args.crop_scale,
            number=args.number,
        )
    if args.command == "crop":
        return run_crop(args.pdf, page=args.page, bbox=args.bbox, scale=args.scale, out=args.out)
    if args.command == "marker":
        return run_marker_extract(
            args.pdf,
            page=args.page,
            artifact=args.artifact,
            command=args.marker_cmd,
            version=args.marker_version,
        )
    return None


def _dispatch_review(args, stdin):
    if args.command == "approve":
        return run_approve(
            args.root,
            source_id=args.source_id,
            label=args.label,
            approver=args.approver,
            note=args.note,
            stdin=stdin,
            bindings=args.bindings,
        )
    if args.command == "review":
        return run_review(
            args.root,
            source_id=args.source_id,
            label=args.label,
            bindings=args.bindings,
            out=args.out,
            open_view=not args.no_open,
        )
    return None


def main(
    argv: Sequence[str] | None = None,
    *,
    opener: Callable[..., object] | None = None,
    stdin: object | None = None,
) -> int:
    """Entry point: parse ``argv`` and dispatch. Returns the exit code.

    ``opener`` is threaded through to :func:`~c5t.verification.packs.paper.eprint.fetch_eprint`
    for ``--arxiv``; ``stdin`` is the stream ``approve`` reads its confirmation
    from. Tests pass fakes; production leaves both ``None`` (``sys.stdin``).
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    problem = _dispatch_import(args, opener)
    if problem is not None:
        return problem
    problem = _dispatch_render(args)
    if problem is not None:
        return problem
    problem = _dispatch_review(args, stdin)
    if problem is not None:
        return problem
    if args.command == "verify-receipt":
        return run_verify_receipt(args.root, source_id=args.source_id, label=args.label)
    if args.command == "verify-ledger":
        return run_verify_ledger(args.root, repo=args.repo, path=args.path)
    if args.command == "export-spec":
        return run_export_spec(
            args.root, source_id=args.source_id, label=args.label, out=args.out, latex=args.latex
        )
    if args.command == "zotero":
        return zotero.run(args.data_dir, args.key)
    if args.command == "list":
        return run_list(args.root)
    parser.error(f"unknown command {args.command!r}")  # pragma: no cover
    return EXIT_ERROR  # pragma: no cover


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
