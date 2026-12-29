"""Reading a local PDF and rendering one page whole, or one region of it.

PDFium (``pypdfium2``) reads and renders. v0.1b renders the whole page; v0.2b adds
:func:`render_region`, a deterministic
crop of a bbox on one page (see :func:`validate_bbox` for the coordinate
convention). There is still no OCR, deliberately. The page render is *visual evidence*: a human
compares the picture with the equation. Text extraction is never treated as truth, because a
PDF's text layer can disagree with what the page shows: :func:`find_equation` uses it only to
point at the printed equation number, and the human still judges the picture it leads to.

The invariants here are about refusing input, so they run before anything is
written:

* the file must actually be a PDF — the ``%PDF-`` magic is checked against the
  bytes that were read, not against the extension;
* the body must be non-empty and within a stated ceiling, so a runaway file is
  refused instead of buffered;
* an encrypted PDF is refused outright: the human cannot look
  at a page they cannot open, and a password is not provenance;
* the requested page must exist, and a document with more pages than the stated
  limit is refused rather than rendered;
* the page's pixel area at the fixed 2x matrix must be within
  :data:`MAX_RENDER_PIXELS`, checked from the page rectangle *before* any pixmap
  is allocated, because the mediabox is attacker-controlled and a 14400 pt page
  would otherwise ask for a 28800 x 28800 render.

The render is deterministic: the same bytes and the same page produce the same
PNG, because the matrix is fixed at 2x, alpha is off, and the PNG encoder is
given no timestamp. That determinism is what lets ``png_sha256`` be part of an
approval receipt: a digest that changed between two runs would make every
receipt unverifiable.
"""

from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass

import numpy as np
import pypdfium2 as pdfium

__all__ = [
    "CROP_RENDERER",
    "MAX_CROP_SCALE",
    "MAX_PAGES",
    "MAX_PDF_BYTES",
    "MAX_RENDER_PIXELS",
    "PDF_MAGIC",
    "WHOLE_MAX_PAGES",
    "BookSpot",
    "CropRender",
    "PdfError",
    "PdfPage",
    "PngRender",
    "find_equation",
    "inspect_pdf",
    "kept_pdf",
    "pdf_title",
    "render_page",
    "render_region",
    "sha256_bytes",
    "validate_bbox",
    "validate_scale",
]

#: The first bytes of every PDF. Checked on the raw bytes, so a ``.pdf`` name on
#: an HTML file or a zip is refused by content rather than by trust.
PDF_MAGIC = b"%PDF-"

#: Ceiling on the PDF file itself. A paper is a few MB; 100 MB is generous and
#: still bounds what a single ``add`` will read into memory.
MAX_PDF_BYTES = 100 * 1024 * 1024

#: Ceiling on ``page_count``. A monograph is under this; a document claiming
#: more is refused before any page is touched, because rendering is per page and
#: the count is what an attacker controls.
MAX_PAGES = 2000

#: A PDF of at most this many pages (a paper) is stored whole; a longer one (a
#: book) is stored as the cited page alone, with the whole file's sha256 kept
#: beside it (the owner, 14/12: "Livro pode ser páginas, mas Papers podem ser PDF
#: inteiros ... máximo de 80 paginas"; "vale pra tudo").
WHOLE_MAX_PAGES = 80

#: Ceiling on ``width * height`` of the render, in pixels, at the fixed 2x matrix.
#: A0 (841 x 1189 mm) renders to about 4768 x 6741 = 32 Mpx at 2x, so 40 Mpx admits
#: every real paper page and its 120 MB RGB pixmap, while refusing a forged
#: mediabox before the allocation is attempted.
MAX_RENDER_PIXELS = 40_000_000

#: Render scale. 2x is the fixed matrix: enough to read a fraction, and constant
#: so the same page always produces the same PNG bytes.
_RENDER_ZOOM = 2.0


class PdfError(ValueError):
    """A PDF could not be read, or is not one this slice will accept."""


def sha256_bytes(raw: bytes) -> str:
    """SHA-256 of ``raw``, lowercase hex — the artifact digest."""
    return hashlib.sha256(raw).hexdigest()


class PdfPage:
    """What inspection learned about a PDF, before anything is rendered.

    Attributes:
        raw: The exact bytes the digests describe.
        sha256: Digest of ``raw``.
        page_count: Number of pages in the document.
    """

    __slots__ = ("page_count", "raw", "sha256")

    def __init__(self, raw: bytes, page_count: int) -> None:
        self.raw = raw
        self.sha256 = sha256_bytes(raw)
        self.page_count = page_count

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"PdfPage(sha256={self.sha256!r}, page_count={self.page_count})"


class PngRender:
    """One rendered page.

    Attributes:
        page: The 1-based page number that was rendered.
        raw: The PNG bytes.
        sha256: Digest of ``raw``.
    """

    __slots__ = ("page", "raw", "sha256")

    def __init__(self, page: int, raw: bytes) -> None:
        self.page = page
        self.raw = raw
        self.sha256 = sha256_bytes(raw)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"PngRender(page={self.page}, sha256={self.sha256!r})"


def _open(raw: bytes) -> pdfium.PdfDocument:
    """The document, to be used in a ``with``; every refusal is a :class:`PdfError`."""
    try:
        return pdfium.PdfDocument(raw)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PdfError("PDF needs a password; an encrypted PDF cannot be approved") from exc
        raise PdfError(f"cannot read PDF: {exc}") from exc


def _checked_page(raw: bytes, page: object, max_pages: int) -> PdfPage:
    """The inspected PDF, once ``page`` is known to be one of its 1-based pages."""
    inspected = inspect_pdf(raw, max_pages=max_pages)
    if not isinstance(page, int) or isinstance(page, bool):
        raise PdfError(f"page must be an int, got {type(page).__name__}")
    if not 1 <= page <= inspected.page_count:
        raise PdfError(f"page {page} is outside 1..{inspected.page_count}")
    return inspected


def _png(bitmap: pdfium.PdfBitmap) -> bytes:
    buffer = io.BytesIO()
    bitmap.to_pil().save(buffer, format="PNG")
    return buffer.getvalue()


def pdf_title(raw: bytes) -> str | None:
    """The title in the document's metadata: a display hint, never evidence."""
    with _open(raw) as document:
        return " ".join(document.get_metadata_value("Title").split()) or None


def inspect_pdf(
    raw: bytes, *, max_bytes: int = MAX_PDF_BYTES, max_pages: int = MAX_PAGES
) -> PdfPage:
    """Validate a PDF body and report its page count.

    Args:
        raw: The bytes exactly as read from disk. Never re-encoded.
        max_bytes: Refuse a body larger than this.
        max_pages: Refuse a document claiming more pages than this.

    Returns:
        A :class:`PdfPage` holding the bytes, their digest and the page count.

    Raises:
        PdfError: The body is empty, not a PDF, over a limit, encrypted, or
            unreadable by the PDF library.
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise PdfError(f"expected bytes, got {type(raw).__name__}")
    body = bytes(raw)
    if not body:
        raise PdfError("PDF is empty")
    if not body.startswith(PDF_MAGIC):
        raise PdfError(f"not a PDF: body starts with {body[:8]!r}")
    if len(body) > max_bytes:
        raise PdfError(f"PDF is {len(body)} bytes, over the {max_bytes}-byte limit")

    with _open(body) as document:
        page_count = len(document)
    if page_count < 1:
        raise PdfError("PDF has no pages")
    if page_count > max_pages:
        raise PdfError(f"PDF has {page_count} pages, over the {max_pages}-page limit")

    return PdfPage(body, page_count)


def kept_pdf(raw: bytes, page: int) -> tuple[bytes, int]:
    """The bytes to store for a PDF cited at ``page``, and that page's number in them.

    At most :data:`WHOLE_MAX_PAGES` pages: ``raw`` itself and ``page``. Longer: a
    one-page PDF holding ``page`` alone, and ``1``.

    Raises:
        PdfError: ``raw`` is not an acceptable PDF, or ``page`` is not in it.
    """
    inspected = inspect_pdf(raw)
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= inspected.page_count:
        raise PdfError(f"page {page!r} is outside 1..{inspected.page_count}")
    if inspected.page_count <= WHOLE_MAX_PAGES:
        return inspected.raw, page
    with _open(inspected.raw) as source, pdfium.PdfDocument.new() as one:
        one.import_pages(source, [page - 1])
        buffer = io.BytesIO()
        one.save(buffer)
        return buffer.getvalue(), 1


def render_page(
    raw: bytes,
    page: int,
    *,
    max_pages: int = MAX_PAGES,
    max_pixels: int = MAX_RENDER_PIXELS,
) -> PngRender:
    """Render one 1-based page to a whole-page PNG at the fixed 2x matrix.

    Args:
        raw: The PDF's bytes, exactly as they were hashed.
        page: 1-based page number. ``0`` and ``page_count + 1`` are refused.
        max_pages: Same ceiling :func:`inspect_pdf` applies.
        max_pixels: Refuse a page whose 2x render would exceed this many pixels.

    Returns:
        A :class:`PngRender` with the PNG bytes and their digest.

    Raises:
        PdfError: The page is out of range, the document is encrypted, the
            render would exceed ``max_pixels``, or the render failed.
    """
    inspected = _checked_page(raw, page, max_pages)
    with _open(inspected.raw) as document:
        loaded = document[page - 1]
        width, height = (math.ceil(side * _RENDER_ZOOM) for side in loaded.get_size())
        if width * height > max_pixels:  # checked before anything is allocated
            raise PdfError(
                f"page {page} would render to {width}x{height} = {width * height} "
                f"pixels, over the {max_pixels}-pixel limit"
            )
        try:
            png = _png(loaded.render(scale=_RENDER_ZOOM))
        except Exception as exc:  # pragma: no cover - defensive
            raise PdfError(f"cannot render page {page}: {exc}") from exc

    if not png:
        raise PdfError(f"page {page} rendered to an empty PNG")
    return PngRender(page, png)


# ---- v0.2b: deterministic region crop ---------------------------------------

#: Name of the renderer recorded with every crop. The version is PDFium's and
#: pypdfium2's together, because either one can change the rasterised bytes.
CROP_RENDERER = "pypdfium2"

#: Largest accepted crop scale. A crop is a small region read closely, so it may
#: be rendered larger than the whole-page 2x, but not without bound.
MAX_CROP_SCALE = 8.0


def _real(value: object, name: str) -> float:
    """A finite int or float, never a bool, as a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PdfError(f"{name} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise PdfError(f"{name} must be finite, got {value!r}")
    return number


def validate_bbox(bbox: object) -> tuple[float, float, float, float]:
    """Check a bbox's shape, without a page: four finite, ordered, non-negative numbers.

    The convention is ``(x0, y0, x1, y1)`` in PDF points
    (1/72 inch), origin at the **top-left** of the displayed page, x to the right,
    y **down**. ``x0 < x1`` and ``y0 < y1`` are required: an inverted box is
    refused, not swapped, and a zero-width or zero-height box is refused as empty.

    Raises:
        PdfError: Wrong shape, a bool or non-number, a non-finite value, a
            negative coordinate, or an inverted or empty box.
    """
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise PdfError(f"bbox must be four numbers (x0, y0, x1, y1), got {bbox!r}")
    x0, y0, x1, y1 = (_real(v, f"bbox[{i}]") for i, v in enumerate(bbox))
    if min(x0, y0, x1, y1) < 0:
        raise PdfError(f"bbox has a negative coordinate: {bbox!r}")
    if x0 == x1 or y0 == y1:
        raise PdfError(f"bbox is empty: {bbox!r}")
    if x0 > x1 or y0 > y1:
        raise PdfError(f"bbox is inverted (need x0 < x1 and y0 < y1): {bbox!r}")
    return (x0, y0, x1, y1)


def validate_scale(scale: object) -> float:
    """A finite scale in ``(0, MAX_CROP_SCALE]``; bools refused."""
    number = _real(scale, "scale")
    if not 0 < number <= MAX_CROP_SCALE:
        raise PdfError(f"scale must be in (0, {MAX_CROP_SCALE}], got {scale!r}")
    return number


@dataclass(frozen=True, slots=True)
class CropRender:
    """One rendered region of one page: the crop's evidence record.

    ``raw`` is the PNG; everything else is what a verifier needs to re-render it
    and check that the bytes are the same.
    """

    renderer: str
    renderer_version: str
    doc_sha256: str
    page: int
    bbox: tuple[float, float, float, float]
    scale: float
    raw: bytes
    sha256: str

    def to_dict(self) -> dict[str, object]:
        """The JSON record: every field but the PNG bytes, plus their count."""
        return {
            "renderer": self.renderer,
            "renderer_version": self.renderer_version,
            "doc_sha256": self.doc_sha256,
            "page": self.page,
            "bbox": list(self.bbox),
            "scale": self.scale,
            "crop_sha256": self.sha256,
            "crop_png_bytes": len(self.raw),
        }


def _render_box(document, page, box, zoom, max_pixels):
    loaded = document[page - 1]
    if loaded.get_rotation():
        raise PdfError(f"page {page} is rotated {loaded.get_rotation()} degrees; crop refused")
    width, height = loaded.get_size()
    if box[2] > width or box[3] > height:
        raise PdfError(f"bbox {box} leaves page {page} (0, 0, {width}, {height})")
    full = (math.ceil(width * zoom), math.ceil(height * zoom))
    # Rounded outward, so a non-empty bbox is always at least 1x1 pixel.
    left, top = math.floor(box[0] * zoom), math.floor(box[1] * zoom)
    right = min(math.ceil(box[2] * zoom), full[0])
    bottom = min(math.ceil(box[3] * zoom), full[1])
    pixels = (right - left) * (bottom - top)
    if pixels > max_pixels:
        raise PdfError(
            f"crop would render to {right - left}x{bottom - top} = {pixels} "
            f"pixels, over the {max_pixels}-pixel limit"
        )
    cut = (left, full[1] - bottom, full[0] - right, top)
    try:
        # render() rounds each cut up: half a pixel less lands on the whole number.
        png = _png(loaded.render(scale=zoom, crop=tuple(max(0.0, (c - 0.5) / zoom) for c in cut)))
    except Exception as exc:  # pragma: no cover - defensive
        raise PdfError(f"cannot render a crop of page {page}: {exc}") from exc
    return png


def render_region(
    raw: bytes,
    page: int,
    *,
    bbox: object,
    scale: object = _RENDER_ZOOM,
    max_pages: int = MAX_PAGES,
    max_pixels: int = MAX_RENDER_PIXELS,
) -> CropRender:
    """Render the ``bbox`` region of one 1-based page to a PNG, deterministically.

    Args:
        raw: The PDF's bytes, exactly as they were hashed.
        page: 1-based page number, as in :func:`render_page`.
        bbox: ``(x0, y0, x1, y1)`` in points, top-left origin, y down — see
            :func:`validate_bbox`. Coordinates are relative to the displayed
            CropBox (normalized to (0, 0)), not the raw MediaBox.
            It must lie inside the page; touching the edge exactly is allowed,
            crossing it is refused, never clamped.
        scale: Zoom applied to the region; :func:`validate_scale`.
        max_pages: Same ceiling :func:`inspect_pdf` applies.
        max_pixels: Refuse a crop whose render would exceed this many pixels.

    Returns:
        A :class:`CropRender`. Same bytes, page, bbox and scale give the same PNG:
        the render is fixed by ``scale``, it is opaque, and PNG carries no time.

    Raises:
        PdfError: Any refusal above, a rotated page (its displayed and stored
            coordinates differ, so a bbox would be ambiguous), or a failed render.
    """
    box = validate_bbox(bbox)
    zoom = validate_scale(scale)
    inspected = _checked_page(raw, page, max_pages)
    with _open(inspected.raw) as document:
        png = _render_box(document, page, box, zoom, max_pixels)

    return CropRender(
        renderer=CROP_RENDERER,
        renderer_version=f"pypdfium2 {pdfium.PYPDFIUM_INFO}; pdfium {pdfium.PDFIUM_INFO}",
        doc_sha256=inspected.sha256,
        page=page,
        bbox=box,
        scale=zoom,
        raw=png,
        sha256=sha256_bytes(png),
    )


# ---- finding a printed equation ----------------------------------------------

#: Blank height, in points, that ends an equation: more than a fraction bar's gap, less
#: than the space above and below a displayed equation.
_BLANK_PT = 3.0

#: How far, in points, the number may sit above or below the row of its equation.
_NUMBER_OFF_PT = 7.0

#: Clear space, in points, a printed equation number has on its left.
_NUMBER_GAP_PT = 12.0


@dataclass(frozen=True, slots=True)
class BookSpot:
    """Where a numbered equation is printed: 1-based page, and its box in points."""

    page: int
    bbox: tuple[float, float, float, float]


def _number_boxes(page: pdfium.PdfPage, number: str) -> list[tuple[float, float, float, float]]:
    """PDFium boxes (left, bottom, right, top) of ``number`` alone at the end of a line."""
    text, width = page.get_textpage(), page.get_width()
    search, found = text.search(number), []
    while (hit := search.get_next()) is not None:
        chars = [text.get_charbox(hit[0] + k) for k in range(hit[1])]
        left, bottom = min(c[0] for c in chars), min(c[1] for c in chars)
        right, top = max(c[2] for c in chars), max(c[3] for c in chars)
        before = text.get_text_bounded(left - _NUMBER_GAP_PT, bottom, left - 0.1, top)
        after = text.get_text_bounded(right + 0.1, bottom, width, top)
        if before.strip() in ("", "(") and after.strip() in ("", ")"):
            found.append((left, bottom, right, top))
    return found


def _equation_box(
    page: pdfium.PdfPage, number: tuple[float, float, float, float]
) -> tuple[float, float, float, float] | None:
    """The ink on the number's row, grown up and down to the first blank strip; else ``None``."""
    zoom = _RENDER_ZOOM
    ink = (
        page.render(scale=zoom, grayscale=True)
        .to_numpy()
        .reshape(math.ceil(page.get_height() * zoom), -1)
        < 200
    )
    left, bottom, _right, top = number
    first = int((page.get_height() - top) * zoom)
    last = int((page.get_height() - bottom) * zoom)
    beside = ink[:, : int((left - _NUMBER_GAP_PT / 2) * zoom)]
    if not beside[first:last].any():  # some books print the number a little above or below
        near = max(0, first - int(_NUMBER_OFF_PT * zoom))
        rows = np.flatnonzero(beside[near : last + int(_NUMBER_OFF_PT * zoom)].any(axis=1))
        if not len(rows):
            return None
        first, last = min(first, near + int(rows[0])), max(last, near + int(rows[-1]) + 1)
    blank = int(_BLANK_PT * zoom)
    while first > 0 and beside[max(0, first - blank) : first].any():
        first -= 1
    while last < len(ink) and beside[last : last + blank].any():
        last += 1
    columns = np.flatnonzero(ink[first:last].any(axis=0))
    height, width = ink.shape
    x0, x1 = max(0, columns[0] - blank), min(width, columns[-1] + blank)
    y0, y1 = max(0, first - blank), min(height, last + blank)
    size = page.get_size()
    return (
        float(x0 / zoom),
        float(y0 / zoom),
        min(float(x1 / zoom), size[0]),
        min(float(y1 / zoom), size[1]),
    )


def find_equation(raw: bytes, number: str) -> BookSpot:
    """The page and box of the equation printed with ``number`` (e.g. ``"10.8"``).

    The number is looked up in the text layer, alone at the right end of a line; the box is
    the ink beside it, so equations drawn as shapes are found as well as typed ones.

    shortcut: single-column pages with the number on the right; use ``--page``/``--bbox``
    elsewhere, and extend this when a two-column paper is needed.

    Raises:
        PdfError: Not an acceptable PDF, or the number is found nowhere or more than once.
    """
    if not number.strip():
        raise PdfError("the equation number is empty")
    spots = []
    with _open(inspect_pdf(raw).raw) as document:
        for index in range(len(document)):
            page = document[index]
            if page.get_rotation():
                continue
            for box in _number_boxes(page, number.strip()):
                if (bbox := _equation_box(page, box)) is not None:
                    spots.append(BookSpot(index + 1, bbox))
    if len(spots) != 1:
        where = ", ".join(str(spot.page) for spot in spots[:10]) or "no page"
        raise PdfError(f"equation {number} is printed on {where}; give --page and --bbox")
    return spots[0]
