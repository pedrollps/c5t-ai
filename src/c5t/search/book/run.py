"""Find every wanted equation, crop it and write book-check.json for the book screen."""

from __future__ import annotations

import json
from pathlib import Path

from c5t.search.book import paths
from c5t.search.book.crop import crop_png
from c5t.search.book.locate import Candidate, ToolMissingError, find
from c5t.search.book.wants import Wanted

FORMAT = "c5t.book.v1"
NOTE = "Crops found and cut by c5t-book. They are not a verdict: the owner's eye is the proof."
CLOSE = 0.5  # a second place this close to the best makes the find ambiguous


def build(wanted: list[Wanted], out_dir: Path, ask=None) -> dict:
    """Locate and crop each equation; ambiguous and missing ones are listed, never guessed."""
    report: dict = {"format": FORMAT, "note": NOTE, "items": [], "not_found": []}
    for want in wanted:
        try:
            pdf, pdf_note = paths.pdf_for(want.source, ask)
            found = find(pdf, want.label, want.hint, want.page, want.extra_lines)
        except (paths.PathsError, ToolMissingError) as exc:
            report["not_found"].append(_missing(want, str(exc)))
            continue
        if not found:
            where = f"page {want.page}" if want.page else "the PDF"
            report["not_found"].append(_missing(want, f"{want.label} not found in {where}"))
            continue
        report["items"].append(_item(want, pdf, pdf_note, found, out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "book-check.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return report


def _item(want: Wanted, pdf: Path, pdf_note: str, found: list[Candidate], out_dir: Path) -> dict:
    best = found[0]
    rivals = [c.page for c in found[1:] if c.score >= best.score - CLOSE]
    crop_name = f"crops/{want.item_id}-p{best.page}.png"
    sha = crop_png(pdf, best.page, best.crop_box, out_dir / crop_name)
    item = {
        "id": want.item_id,
        "claim_id": want.claim_id,
        "source": want.source,
        "label": want.label,
        "page": best.page,
        "crop": crop_name,
        "crop_sha256": sha,
        "equation_latex": want.latex,
        "status": "ambiguous" if rivals else "found",
        "why": list(best.why),
        "box": [round(v, 1) for v in best.crop_box],
        "pdf": str(pdf),
        "pdf_sha256": paths.sha256_file(pdf),
    }
    if rivals:
        item["also_on_pages"] = sorted(set(rivals))
        item["next"] = "set page = N for this equation in book.toml to pick the right one"
    if pdf_note:
        item["pdf_note"] = pdf_note
    return item


def _missing(want: Wanted, reason: str) -> dict:
    return {"id": want.item_id, "source": want.source, "label": want.label, "reason": reason}
