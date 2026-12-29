r"""Turns a report spec, a style and receipts into one ``.tex`` file.

The body never holds a typed number from a result. It writes ``\fromreceipt{CLAIM-ID}``
and the renderer puts in the value of that claim's PASS receipt as
``\receiptvalue{CLAIM-ID}{number}{unit}``, with the style's separators.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from c5t.verification.packs.writing.annex import build_rows, render_tex
from c5t.verification.packs.writing.latex import escape, format_number, format_unit, macro_pattern
from c5t.verification.packs.writing.receipts import Claim, Receipt, load_claims, load_receipts
from c5t.verification.packs.writing.result import BadInputError, RenderError
from c5t.verification.packs.writing.style import Style

FROM_RECEIPT = macro_pattern("fromreceipt")
RECEIPT_MACRO = r"\newcommand{\receiptvalue}[3]{#2#3}"


@dataclass(frozen=True)
class Section:
    title: str
    path: Path


@dataclass(frozen=True)
class ReportSpec:
    base: Path
    metadata: dict[str, str]
    sections: tuple[Section, ...]
    claims_path: Path
    receipts_path: Path
    equations_path: Path | None
    annex: bool

    def sources(self) -> list[tuple[Section, str]]:
        try:
            return [(s, s.path.read_text("utf-8")) for s in self.sections]
        except (OSError, UnicodeDecodeError) as exc:
            raise BadInputError(f"can't read a section file: {exc}") from exc


@dataclass(frozen=True)
class Sources:
    """Everything a report is made from, read once."""

    spec: ReportSpec
    claims: list[Claim]
    receipts: list[Receipt]


def load_report(path: Path) -> ReportSpec:
    try:
        raw = tomllib.loads(path.read_text("utf-8"))
        base = path.parent
        content = raw["content"]
        sections = tuple(Section(str(s["title"]), base / s["file"]) for s in content["sections"])
        equations = content.get("equations")
        return ReportSpec(
            base=base,
            metadata={str(k): str(v) for k, v in raw.get("metadata", {}).items()},
            sections=sections,
            claims_path=base / content["claims"],
            receipts_path=base / content["receipts"],
            equations_path=base / equations if equations else None,
            annex=bool(content.get("annex", True)),
        )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        raise BadInputError(f"can't read report spec {path.name}: {exc}") from exc


def load_sources(report_path: Path) -> Sources:
    spec = load_report(report_path)
    return Sources(spec, load_claims(spec.claims_path), load_receipts(spec.receipts_path))


def receipt_value(claim_id: str, receipts: list[Receipt]) -> Receipt:
    """The one PASS receipt value of a claim. Anything else can't be printed as a result."""
    mine = [r for r in receipts if r.claim_id == claim_id and r.value is not None]
    if not mine:
        raise RenderError(f"no receipt value for {claim_id}")
    if any(r.verdict != "PASS" for r in mine):
        raise RenderError(f"{claim_id}: a receipt with a value did not PASS")
    if len({(r.value, r.unit) for r in mine}) > 1:
        raise RenderError(f"{claim_id}: receipts disagree on the value")
    return mine[0]


def resolve_numbers(body: str, receipts: list[Receipt], style: Style) -> str:
    def put(match: re.Match[str]) -> str:
        claim_id = match.group(1).strip()
        receipt = receipt_value(claim_id, receipts)
        if receipt.value is None:
            raise BadInputError(f"{claim_id}: its receipt has no value")
        number = format_number(receipt.value, style.numbers)
        unit = format_unit(receipt.unit, style.numbers)
        return rf"\receiptvalue{{{claim_id}}}{{{number}}}{{{unit}}}"

    return FROM_RECEIPT.sub(put, body)


def _package_line(name: str, options: str) -> str:
    return rf"\usepackage[{options}]{{{name}}}" if options else rf"\usepackage{{{name}}}"


def preamble(style: Style, metadata: dict[str, str]) -> list[str]:
    doc = style.document
    options = f"[{','.join(doc.options)}]" if doc.options else ""
    lines = [rf"\documentclass{options}{{{doc.doc_class}}}"]
    lines += [_package_line(p.name, p.options) for p in doc.packages]
    lines += list(style.engine().preamble) + list(doc.extra_preamble) + [RECEIPT_MACRO]
    missing = [k for k in style.required_metadata if not metadata.get(k)]
    if missing:
        raise RenderError(f"report metadata missing: {', '.join(missing)}")
    lines.append(rf"\newcommand{{\reportrevision}}{{{escape(metadata.get('revision', ''))}}}")
    lines.append(rf"\title{{{escape(metadata.get('title', ''))}}}")
    lines.append(rf"\author{{{escape(metadata.get('author', ''))}}}")
    date = escape(metadata.get("date", ""))
    lines.append(rf"\date{{\reportrevision{{}} --- {date}}}")
    return lines


def render(sources: Sources, style: Style) -> str:
    """The whole report as one ``.tex`` string. Same inputs give the same string."""
    spec = sources.spec
    lines = [*preamble(style, spec.metadata), r"\begin{document}", r"\maketitle"]
    lines += list(style.document.body_prefix)
    for section, body in spec.sources():
        lines.append(rf"\section{{{escape(section.title)}}}")
        lines.append(resolve_numbers(body, sources.receipts, style).rstrip("\n"))
    if spec.annex:
        rows = build_rows(sources.claims, sources.receipts)
        lines += [r"\clearpage", render_tex(rows, style.annex).rstrip("\n")]
    lines += [r"\end{document}", ""]
    return "\n".join(lines)
