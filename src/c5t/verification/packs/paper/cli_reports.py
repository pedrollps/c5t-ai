"""Verify, review and export paper evidence and define CLI options."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import sympy

from c5t.verification.packs.common import SCHEMA, validate_equation_spec

from . import equations, pdf, verify, view, zotero
from .cli_shared import EXIT_OK, RESERVED_IDENTS, _exit_for, _fail
from .cli_sources import _load_symbols, _symbols_path
from .sources import (
    EquationRecord,
    SourceStore,
    SourceStoreError,
    sha256_bytes,
    write_atomic,
)


def run_verify_receipt(root: Path, *, source_id: str, label: str) -> int:
    """Implement ``verify-receipt``: recompute every hash and fail closed."""
    store = SourceStore(root)
    identifier = equations.equation_id(source_id, label)
    try:
        records = store.read_equations()
    except SourceStoreError as exc:
        return _fail(str(exc))
    record = next((item for item in records if item.id == identifier), None)
    if record is None:
        return _fail(
            f"equation {identifier!r} is not in {store.path}: an unapproved equation has no receipt"
        )

    verdicts = verify.verify_equation(root, record)
    for verdict in verdicts:
        print(verdict.render())
    code = _exit_for(verdicts)
    if code == EXIT_OK:
        print(f"verified {identifier} ({len(verdicts)} check(s))")
    return code


def run_verify_ledger(root: Path, *, repo: Path, path: str) -> int:
    """Implement ``verify-ledger`` against the protected base, never a chosen one.

    The base is :func:`c5t.verification.packs.paper.verify.protected_base`; when it cannot be
    derived the report is INDETERMINATE (exit 3), not a PASS and not a FAIL.
    """
    verdicts = verify.verify_ledger(root, repo=repo, path=path)
    for verdict in verdicts:
        print(verdict.render())
    code = _exit_for(verdicts)
    if code == EXIT_OK:
        print(f"verified {len(verdicts)} block(s) against merge-base(main, HEAD):{path}")
    return code


def _verified_equation(
    root: Path, source_id: str, label: str
) -> tuple[EquationRecord, equations.SymbolTable]:
    """A locked equation that verify-receipt would pass, with its approved symbol table.

    Raises:
        SourceStoreError: Not locked, not verified, or the table is not the approved one.
    """
    store = SourceStore(root)
    identifier = equations.equation_id(source_id, label)
    record = next((r for r in store.read_equations() if r.id == identifier), None)
    if record is None:
        raise SourceStoreError(f"equation {identifier!r} is not locked in {store.path}")
    # Only what verify-receipt would pass: bytes, receipt and canonical form.
    bad = [v.render() for v in verify.verify_equation(root, record) if v.status != verify.PASS]
    if bad:
        raise SourceStoreError(f"{identifier} does not verify: " + "; ".join(bad))
    table, table_bytes = _load_symbols(root, source_id)
    if equations.symbol_table_hash(table_bytes) != record.symbols_sha256:
        raise SourceStoreError(f"{_symbols_path(root, source_id)} is not the approved table")
    return record, table


def run_review(
    root: Path,
    *,
    source_id: str,
    label: str,
    bindings: Path | None,
    out: Path | None,
    open_view: bool = True,
) -> int:
    """Implement ``review``: the equation view of a locked, verified equation; signs nothing."""
    try:
        record, table = _verified_equation(root, source_id, label)
        image, caption = view.paper_image(root, record)
        picture = view.equation_view(
            identifier=record.id,
            image_png=image,
            image_caption=caption,
            parsed_latex=record.sympy_latex,
            typed_latex=record.latex,
            table=table,
            bindings=bindings,
            target=view.solved_symbol(equations.canonicalise(record.latex).expression),
        )
        path = view.write_view(root / ".views", record.id, picture, out)
    except (SourceStoreError, equations.EquationError, pdf.PdfError, view.ViewError) as exc:
        return _fail(str(exc))
    print(f"wrote {path}")
    from .cli import _is_tty

    view.show(path, watching=open_view and _is_tty(sys.stdout))
    return EXIT_OK


def _extract_target(form, identifier):
    whole = form.expression
    if not isinstance(whole, sympy.core.relational.Relational):
        return whole, None
    if not isinstance(whole, sympy.Eq):
        raise equations.EquationError(f"{identifier} is an inequality; only '=' is exportable")
    left, right = whole.lhs, whole.rhs
    if isinstance(left, sympy.Derivative) or isinstance(right, sympy.Derivative):
        raise SourceStoreError(
            f"derivative_lhs_unsupported: {identifier} defines a derivative, not a symbol"
        )
    # Resolved form: the isolated declared symbol is the target, the other side the expr.
    for lone, other in ((left, right), (right, left)):
        if isinstance(lone, sympy.Symbol):
            if lone in other.free_symbols:
                raise SourceStoreError(
                    f"target_in_expr: {lone} occurs on both sides of {identifier}"
                )
            target, whole = lone, other
            break
    else:
        raise SourceStoreError(
            f"implicit_equation: neither side of {identifier} is an isolated symbol"
        )
    return whole, target


def _export_symbols(whole, target, table):
    rename: dict[sympy.Symbol, sympy.Symbol] = {}
    symbols: dict[str, dict[str, object]] = {}
    used = sorted(whole.free_symbols | ({target} if target is not None else set()), key=str)
    for free in used:
        spec = table.specs.get(str(free))
        if spec is None:
            raise SourceStoreError(
                f"symbol {str(free)!r} has no ident/domain/assumptions in the symbol table"
            )
        ident = str(spec["ident"])
        if ident in RESERVED_IDENTS:
            raise SourceStoreError(f"symbol {str(free)!r}: ident {ident!r} is a reserved name")
        rename[free] = sympy.Symbol(ident)
        symbols[ident] = {
            "domain": spec["domain"],
            "assumptions": spec["assumptions"],
            "unit": table.unit_of(str(free)),
        }
    expression = whole.xreplace(rename)
    return expression, symbols, rename


def build_equation_spec(
    root: Path, *, source_id: str, label: str, latex: str | None = None
) -> dict[str, object]:
    """Build the EquationSpec for one locked, verified equation.

    With ``latex``, the spec of that LaTeX instead, written with the locked equation's
    verified symbol table: how a document's copy of the equation is put in the code's
    terms, so ``equations.spec`` can compare it with the locked one (FX-WRITE, F2).

    Raises:
        SourceStoreError: Not locked, not verified, or the table cannot back it.
        equations.EquationError: The latex no longer parses, or is an inequality.
    """
    record, table = _verified_equation(root, source_id, label)
    identifier = record.id
    latex = record.latex if latex is None else latex
    form = equations.canonicalise(latex)
    table.check_declares(form.free_symbols)
    whole, target = _extract_target(form, identifier)
    expression, symbols, rename = _export_symbols(whole, target, table)
    spec_out: dict[str, object] = {
        "schema": SCHEMA,
        "target": None if target is None else rename[target].name,
        "expr": sympy.sstr(expression),
        "symbols": symbols,
        "source": {
            "ledger_id": record.id,
            "latex_sha256": sha256_bytes(latex.encode("utf-8")),
            "spec_srepr_sha256": sha256_bytes(sympy.srepr(expression).encode("utf-8")),
        },
    }
    errors = validate_equation_spec(spec_out)
    if errors:
        raise SourceStoreError(f"{identifier}: exported spec is invalid: " + "; ".join(errors))
    return spec_out


def run_export_spec(
    root: Path, *, source_id: str, label: str, out: Path | None, latex: str | None = None
) -> int:
    """Implement ``export-spec``: print (or write) one equation's EquationSpec JSON."""
    try:
        spec = build_equation_spec(root, source_id=source_id, label=label, latex=latex)
        text = json.dumps(spec, sort_keys=True, indent=2, ensure_ascii=False) + chr(10)
        if out is not None:
            write_atomic(out, text.encode("utf-8"))
    except (SourceStoreError, equations.EquationError) as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"cannot write {out}: {exc}")
    if out is None:
        print(text, end="")
    else:
        print(f"wrote {out}")
    return EXIT_OK


def run_list(root: Path) -> int:
    """Implement ``list``; print the ledger in order, exit 0 even when empty."""
    store = SourceStore(root)
    try:
        records = store.read()
    except SourceStoreError as exc:
        return _fail(str(exc))

    if not records:
        print(f"no sources under {root}")
        return EXIT_OK

    for record in records:
        labels = ", ".join(record.labels) if record.labels else "-"
        print(f"{record.id}  [{record.kind}]  {record.title}")
        if record.kind == "local_pdf":
            print(f"    page: {record.page} of {record.page_count}  png: {record.png_path}")
        print(f"    labels: {labels}")

    try:
        equations_in_ledger = store.read_equations()
    except SourceStoreError as exc:
        return _fail(str(exc))
    for record in equations_in_ledger:
        print(f"{record.id}  [{record.label}]  {record.sympy_srepr}")
        print(f"    approved: {record.approved_by} at {record.approved_at}")
    print(f"total: {len(records)} source(s), {len(equations_in_ledger)} equation(s)")
    return EXIT_OK


def _add_paper_inputs(subparsers: argparse._SubParsersAction) -> None:
    add = subparsers.add_parser("add", help="ingest one paper and append it to sources.toml")
    add.add_argument("--root", type=Path, required=True, help="corpus directory")
    add.add_argument(
        "--id", dest="source_id", required=True, help="source id, e.g. arxiv:2404.03647"
    )
    add.add_argument("--tex", type=Path, default=None, help="an existing .tex file to ingest")
    add.add_argument("--arxiv", dest="arxiv_id", default=None, help="an arXiv id to download")
    add.add_argument("--pdf", type=Path, default=None, help="a local PDF to ingest")
    add.add_argument("--page", type=int, default=None, help="1-based page to render (with --pdf)")
    add.add_argument(
        "--number",
        default=None,
        help="printed equation number, e.g. 10.8: finds the page; the PDF is asked for once",
    )
    add.add_argument(
        "--title", default=None, help="title to record (default: TeX/PDF title, else the id)"
    )

    fetch = subparsers.add_parser(
        "fetch",
        help=(
            "ingest arXiv entries of an id list or Search candidates "
            "(text/TOML/JSON); DOIs become candidates"
        ),
    )
    fetch.add_argument("--root", type=Path, required=True, help="corpus directory")
    fetch.add_argument("--from", dest="list_file", type=Path, required=True, help="the id list")
    fetch.add_argument(
        "--skip-unresolved",
        action="store_true",
        help="skip candidates with no arXiv id or DOI instead of refusing the file",
    )


def _add_equation_inputs(subparsers: argparse._SubParsersAction) -> None:
    equation = subparsers.add_parser(
        "equation", help="parse one equation and record it as pending approval"
    )
    equation.add_argument("--root", type=Path, required=True, help="corpus directory")
    equation.add_argument("--id", dest="source_id", required=True, help="the PDF source id")
    equation.add_argument("--label", required=True, help="equation label, e.g. eq:power")
    equation.add_argument("--latex", required=True, help="the equation in LaTeX")
    where = equation.add_mutually_exclusive_group(required=True)
    where.add_argument("--page", type=int, help="the page it appears on")
    where.add_argument("--number", help="printed equation number, e.g. 10.8: crops it by itself")
    equation.add_argument(
        "--bbox", default=None, help="optional crop 'x0,y0,x1,y1' in points, top-left origin"
    )
    equation.add_argument("--crop-scale", type=float, default=2.0, help="crop zoom (default 2)")

    crop = subparsers.add_parser("crop", help="render one page region and print its JSON record")
    crop.add_argument("--pdf", type=Path, required=True, help="a local PDF")
    crop.add_argument("--page", type=int, required=True, help="1-based page")
    crop.add_argument("--bbox", required=True, help="'x0,y0,x1,y1' in points, top-left origin")
    crop.add_argument("--scale", type=float, default=2.0, help="zoom (default 2)")
    crop.add_argument("--out", type=Path, default=None, help="write the PNG here")

    mk = subparsers.add_parser(
        "marker", help="candidate equation text from Marker output (never approves)"
    )
    mk.add_argument("--pdf", type=Path, required=True, help="a local PDF")
    mk.add_argument("--page", type=int, required=True, help="1-based page")
    mk.add_argument("--artifact", type=Path, default=None, help="precomputed Marker .json/.md")
    mk.add_argument(
        "--marker-cmd", default="marker_single", help="Marker CLI (default marker_single)"
    )
    mk.add_argument("--marker-version", default=None, help="version to record for --artifact")


def _add_review_commands(subparsers: argparse._SubParsersAction) -> None:
    approve = subparsers.add_parser("approve", help="approve a pending equation (human action)")
    approve.add_argument("--root", type=Path, required=True, help="corpus directory")
    approve.add_argument("--id", dest="source_id", required=True, help="the PDF source id")
    approve.add_argument("--label", required=True, help="equation label")
    approve.add_argument("--approver", required=True, help="the human approving it")
    approve.add_argument("--note", default=None, help="optional note recorded with the approval")
    approve.add_argument(
        "--bindings", type=Path, default=None, help="eq-bindings.toml: the code column of the view"
    )

    review = subparsers.add_parser(
        "review", help="paper | formula | mapping | code view of a locked equation (signs nothing)"
    )
    review.add_argument("--root", type=Path, required=True, help="corpus directory")
    review.add_argument("--id", dest="source_id", required=True, help="the source id")
    review.add_argument("--label", required=True, help="equation label")
    review.add_argument("--bindings", type=Path, default=None, help="eq-bindings.toml")
    review.add_argument("--out", type=Path, default=None, help="PNG path (default under .views)")
    review.add_argument("--no-open", action="store_true", help="write the PNG, do not open it")


def _add_verification_commands(subparsers: argparse._SubParsersAction) -> None:
    verify_receipt = subparsers.add_parser(
        "verify-receipt", help="recompute and check an approval receipt"
    )
    verify_receipt.add_argument("--root", type=Path, required=True, help="corpus directory")
    verify_receipt.add_argument("--id", dest="source_id", required=True, help="the source id")
    verify_receipt.add_argument("--label", required=True, help="equation label")

    verify_ledger = subparsers.add_parser(
        "verify-ledger", help="compare the ledger with its Base B copy in git"
    )
    verify_ledger.add_argument("--root", type=Path, required=True, help="corpus directory")
    verify_ledger.add_argument(
        "--repo", type=Path, required=True, help="git repository; base is merge-base main HEAD"
    )
    verify_ledger.add_argument(
        "--path", default="sources.toml", help="the ledger's path inside the repo"
    )


def _add_output_commands(subparsers: argparse._SubParsersAction) -> None:
    export = subparsers.add_parser(
        "export-spec", help="emit a locked equation as EquationSpec JSON for c5t-phys"
    )
    export.add_argument("--root", type=Path, required=True, help="corpus directory")
    export.add_argument("--id", dest="source_id", required=True, help="the source id")
    export.add_argument("--label", required=True, help="equation label")
    export.add_argument("--out", type=Path, default=None, help="write here (default: stdout)")
    export.add_argument(
        "--latex", default=None, help="this LaTeX in the locked equation's terms instead"
    )

    listing = subparsers.add_parser("list", help="print the recorded sources and equations")
    listing.add_argument("--root", type=Path, required=True, help="corpus directory")


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for ``c5t-paper``."""
    parser = argparse.ArgumentParser(
        prog="c5t-paper",
        description=(
            "Deterministic paper intake: PDF page render, LaTeX equation, "
            "canonical SymPy, human approval, append-only ledger."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    _add_paper_inputs(subparsers)
    _add_equation_inputs(subparsers)
    _add_review_commands(subparsers)
    _add_verification_commands(subparsers)
    _add_output_commands(subparsers)
    zotero.add_parser(subparsers)
    return parser
