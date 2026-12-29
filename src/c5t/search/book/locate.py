"""Find an equation's number in a PDF with pypdfium2 and work out the box of its line."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

Box = tuple[float, float, float, float]  # left, bottom, right, top in PDF points


class ToolMissingError(RuntimeError):
    """pypdfium2 is not installed."""


@dataclass(frozen=True)
class Candidate:
    """One place the number was found, how sure, and the box to crop."""

    page: int
    label_box: Box
    crop_box: Box
    score: float
    why: tuple[str, ...]


def label_variants(label: str) -> list[str]:
    """Ways a book prints an equation number: '(10.8)', '[10.8]', 'Eq. 10.8' from 'eq. 10.8'."""
    number = re.sub(r"^(?:equação|equation|eq)\.?\s*", "", label.strip(), flags=re.IGNORECASE)
    number = number.strip("()[] ")
    return [f"({number})", f"[{number}]", f"({number} )", f"Eq. {number}"]


def pdfium():
    """The pypdfium2 module, or ToolMissingError."""
    try:
        import pypdfium2
    except ImportError as exc:
        raise ToolMissingError("pypdfium2 is not installed") from exc
    return pypdfium2


def find(
    pdf: Path, label: str, hint: tuple[str, ...] = (), page: int | None = None, extra_lines: int = 0
) -> list[Candidate]:
    """Every place label appears, best first; only page `page` when it is given."""
    doc = pdfium().PdfDocument(str(pdf))
    try:
        pages = [page] if page else range(1, len(doc) + 1)
        found: list[Candidate] = []
        for number in pages:
            if 1 <= number <= len(doc):
                found += _page_candidates(doc[number - 1], number, label, hint, extra_lines)
        return sorted(found, key=lambda c: (-c.score, c.page, -c.label_box[3]))
    finally:
        doc.close()


def _page_candidates(
    page, number: int, label: str, hint: tuple[str, ...], extra_lines: int
) -> list[Candidate]:
    width, _ = page.get_size()
    textpage = page.get_textpage()
    try:
        rects = [textpage.get_rect(i) for i in range(textpage.count_rects())]
        text = textpage.get_text_bounded().lower()
        hint_share = sum(h.lower() in text for h in hint) / len(hint) if hint else 0.0
        out = []
        for variant in label_variants(label):
            for box in _search(textpage, variant):
                out.append(_score(number, box, rects, width, hint_share, extra_lines))
        return _dedupe(out)
    finally:
        textpage.close()


def _search(textpage, text: str) -> list[Box]:
    searcher = textpage.search(text, match_case=False)
    boxes = []
    while hit := searcher.get_next():
        start, count = hit
        first, last = textpage.get_charbox(start), textpage.get_charbox(start + count - 1)
        boxes.append((first[0], min(first[1], last[1]), last[2], max(first[3], last[3])))
    return boxes


def _score(
    number: int, box: Box, rects: list[Box], width: float, hint_share: float, extra_lines: int
) -> Candidate:
    why = []
    score = hint_share
    if hint_share:
        why.append(f"hint words on the page: {hint_share:.0%}")
    if box[0] > 0.55 * width:
        score += 2
        why.append("number at the right margin")
    line = [r for r in rects if _same_line(r, box)]
    if not any(r[0] > box[2] + 1 for r in line):
        score += 1
        why.append("last thing on its line")
    return Candidate(number, box, _crop_box(box, line, rects, extra_lines), score, tuple(why))


def _same_line(rect: Box, box: Box) -> bool:
    middle = (rect[1] + rect[3]) / 2
    height = box[3] - box[1]
    return box[1] - 0.6 * height <= middle <= box[3] + 0.6 * height


def _crop_box(box: Box, line: list[Box], rects: list[Box], extra_lines: int) -> Box:
    parts = (list(line) or [box]) + _nearby(box, rects, extra_lines)
    pad = 0.5 * (box[3] - box[1])
    lefts, bottoms, rights, tops = zip(*parts, strict=True)
    return (min(lefts) - pad, min(bottoms) - pad, max(rights) + pad, max(tops) + pad)


def _nearby(box: Box, rects: list[Box], extra_lines: int) -> list[Box]:
    """Text within extra_lines lines above or below the number (for equations on 2+ lines)."""
    if not extra_lines:
        return []
    reach = extra_lines * 1.6 * (box[3] - box[1])
    return [
        r for r in rects if r[3] >= box[1] - reach and r[1] <= box[3] + reach and r[2] <= box[2] + 1
    ]


def _dedupe(found: list[Candidate]) -> list[Candidate]:
    seen: dict[tuple, Candidate] = {}
    for cand in found:
        key = tuple(round(v) for v in cand.label_box)
        if key not in seen or cand.score > seen[key].score:
            seen[key] = cand
    return list(seen.values())
