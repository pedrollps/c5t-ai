"""Render the box of a PDF page to a grayscale PNG file and return its sha256."""

from __future__ import annotations

import hashlib
from pathlib import Path

from c5t.search.book.locate import Box, pdfium
from c5t.search.book.png import gray_png

SCALE = 3.0  # 216 dpi: sharp enough to read sub- and superscripts


def crop_png(pdf: Path, page: int, box: Box, out: Path) -> str:
    """Write the region box of page (1-based) to out as PNG; return the PNG's sha256."""
    doc = pdfium().PdfDocument(str(pdf))
    try:
        sheet = doc[page - 1]
        width, height = sheet.get_size()
        left, bottom = max(0.0, box[0]), max(0.0, box[1])
        right, top = min(width, box[2]), min(height, box[3])
        margins = (left, bottom, width - right, height - top)
        bitmap = sheet.render(scale=SCALE, crop=margins, grayscale=True)
        data = gray_png(bitmap.width, bitmap.height, bitmap.stride, bytes(bitmap.buffer))
    finally:
        doc.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return hashlib.sha256(data).hexdigest()
