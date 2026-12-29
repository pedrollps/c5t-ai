"""Builds Anexo A (one row per Base B claim) from judge receipts, as CSV or TeX.

Row result = the worst receipt of that claim. A claim with no receipt is HYPOTHESIS.
Same claims and receipts give the same bytes, whatever order the receipts came in.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass

from c5t.verification.packs.writing.hashing import canonical_json, sha256_bytes
from c5t.verification.packs.writing.latex import escape
from c5t.verification.packs.writing.receipts import Claim, Receipt
from c5t.verification.packs.writing.result import BadInputError
from c5t.verification.packs.writing.style import AnnexStyle

SEVERITY = {"PASS": 0, "SKIPPED": 1, "HYPOTHESIS": 2, "INDETERMINATE": 3, "FAIL": 4}


@dataclass(frozen=True)
class AnnexRow:
    claim_id: str
    claim: str
    layer: str
    method: str
    result: str
    limit: str
    hash: str
    origin: str
    reproduce: str

    def cell(self, key: str) -> str:
        return str(getattr(self, key))


def _join(values: Iterable[str]) -> str:
    return "; ".join(sorted({v for v in values if v}))


def _validate(claim: Claim, receipts: list[Receipt]) -> None:
    for receipt in receipts:
        if receipt.layer != claim.layer:
            raise BadInputError(
                f"{claim.claim_id}: receipt layer {receipt.layer} is not "
                f"the claim's layer {claim.layer}"
            )
        if receipt.claim is not None and receipt.claim != claim.text:
            raise BadInputError(f"{claim.claim_id}: receipt claim text differs from Base B")


def _row(claim: Claim, receipts: list[Receipt]) -> AnnexRow:
    _validate(claim, receipts)
    if not receipts:
        return AnnexRow(
            claim.claim_id, claim.text, claim.layer, "", "HYPOTHESIS", "", "", "HYPOTHESIS", ""
        )
    worst = max(receipts, key=lambda r: SEVERITY[r.verdict]).verdict
    digest = sha256_bytes(canonical_json(sorted(r.digest for r in receipts)))
    return AnnexRow(
        claim_id=claim.claim_id,
        claim=claim.text,
        layer=claim.layer,
        method=_join(f"{r.method} ({r.tool})" for r in receipts),
        result=worst,
        limit=_join(r.limit for r in receipts),
        hash=digest.removeprefix("sha256:"),
        origin=_join(r.origin for r in receipts),
        reproduce=_join(r.reproduce for r in receipts),
    )


def build_rows(claims: list[Claim], receipts: list[Receipt]) -> list[AnnexRow]:
    """Rows in claim order. A receipt for a claim that Base B doesn't have is refused."""
    known = {c.claim_id for c in claims}
    orphans = sorted({r.claim_id for r in receipts} - known)
    if orphans:
        raise BadInputError(f"receipts for claims not in Base B: {', '.join(orphans)}")
    by_claim: dict[str, list[Receipt]] = {c.claim_id: [] for c in claims}
    for receipt in receipts:
        by_claim[receipt.claim_id].append(receipt)
    return [_row(c, sorted(by_claim[c.claim_id], key=lambda r: r.digest)) for c in claims]


def _display(row: AnnexRow, key: str, style: AnnexStyle) -> str:
    if key == "result":
        return style.result_words[row.result]
    if key == "hash":
        return row.hash[: style.hash_chars] if row.hash else "-"
    return row.cell(key) or "-"


def render_csv(rows: list[AnnexRow], style: AnnexStyle) -> str:
    """CSV with the style's headers; hashes in full so a row can be found again."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([c.header for c in style.columns])
    for row in rows:
        cells = [
            (row.hash or "-") if c.key == "hash" else _display(row, c.key, style)
            for c in style.columns
        ]
        writer.writerow(cells)
    return out.getvalue()


def _tex_cell(row: AnnexRow, key: str, style: AnnexStyle) -> str:
    text = escape(_display(row, key, style))
    return rf"\texttt{{{text}}}" if key in ("hash", "claim_id") else text


def render_tex(rows: list[AnnexRow], style: AnnexStyle) -> str:
    """A longtable with the caption written as-is (no "Table 1:" prefix)."""
    spec = "".join(c.spec for c in style.columns)
    header = " & ".join(escape(c.header) for c in style.columns)
    lines = ["% Anexo A: generated from judge receipts by c5t-writing. Do not edit."]
    if style.title:
        lines.append(rf"\section*{{{escape(style.title)}}}")
    lines.append(r"\begingroup")
    if style.font_size:
        lines.append(style.font_size)
    if style.column_sep:
        lines.append(rf"\setlength{{\tabcolsep}}{{{style.column_sep}}}")
    lines += [
        rf"\begin{{longtable}}{{{spec}}}",
        rf"\caption*{{{escape(style.caption)}}}\\",
        r"\toprule",
        header + r" \\",
        r"\midrule",
        r"\endhead",
    ]
    lines += [" & ".join(_tex_cell(r, c.key, style) for c in style.columns) + r" \\" for r in rows]
    lines += [r"\bottomrule", r"\end{longtable}", r"\endgroup", ""]
    return "\n".join(lines)
