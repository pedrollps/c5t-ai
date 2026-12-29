"""Validate immutable paper sources and equation records."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from . import pdf

#: Kinds of source this slice knows how to ingest. ``local_pdf`` is the v0.1b
#: addition: a PDF page rendered whole, with the digest of the file and of the
#: render. ``pdf`` alone is not a kind, so an id that names one is refused.
SOURCE_KINDS = frozenset({"local_tex", "arxiv", "local_pdf"})

#: Everything outside this set collapses to ``_``; ``.`` and ``-`` are kept
#: because arXiv ids and version suffixes use them.
_SAFE_ID_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_SAFE_ID_COLLAPSE = re.compile(r"_{2,}")

#: The deterministic label scan: the TeX label command, an optional star,
#: optional whitespace, and a brace argument that may not nest braces.
_LABEL_PATTERN = re.compile(r"\\label\*?\s*\{([^{}]*)\}")

#: Keys every ``[[source]]`` block carries, whatever its kind.
_CORE_KEYS = ("id", "kind", "title", "added_at", "labels")

#: Keys a TeX-bearing source carries and a PDF source does not: a ``.tex``
#: source has a document, a ``.pdf`` source has a file and one rendered page.
_TEX_KEYS = ("tex_sha256", "tex_path")

#: Keys a PDF source carries: the whole file, the whole page render, and the
#: page the human will look at. The PDF is never cropped, so one page is the
#: visual evidence and no region coordinates exist to disagree with it.
_PDF_KEYS = ("page_count", "page", "pdf_sha256", "png_sha256", "pdf_path", "png_path")

#: The keys a ``[[equation]]`` block carries, in the order the writer emits them.
_EQUATION_KEYS = (
    "id",
    "source",
    "label",
    "latex",
    "sympy_srepr",
    "sympy_latex",
    "page",
    "symbols",
    "symbols_path",
    "symbols_sha256",
    "pdf_sha256",
    "png_sha256",
    "approved_by",
    "approved_at",
    "receipt_path",
    "receipt_sha256",
)

#: Optional v0.2b keys of an ``[[equation]]``: all three or none. A legacy block
#: has none; a block with a crop is bound to a re-renderable region of its page.
_CROP_KEYS = ("crop_bbox", "crop_scale", "crop_sha256")

#: The keys a ``[[symbol]]`` entry carries inside a ``symbols.toml``.
_SYMBOL_KEYS = ("name", "unit", "description")

#: One backslash and one double quote, as characters (keeps escaping explicit).
_BACKSLASH = chr(92)
_QUOTE = chr(34)

#: The escapes TOML's basic strings require, and what they become.
_ESCAPES: dict[str, str] = {
    _QUOTE: _BACKSLASH + _QUOTE,
    _BACKSLASH: _BACKSLASH + _BACKSLASH,
    chr(8): _BACKSLASH + "b",
    chr(12): _BACKSLASH + "f",
    chr(10): _BACKSLASH + "n",
    chr(13): _BACKSLASH + "r",
    chr(9): _BACKSLASH + "t",
}

#: Characters a TOML basic string may not contain literally: C0 controls other
#: than tab, and DEL. ``\uXXXX`` is how TOML spells them, so the writer must
#: emit the escape rather than the raw byte.
_CONTROL_MAX = 0x20
_DEL = 0x7F


class SourceStoreError(ValueError):
    """``sources.toml`` is missing, malformed, or inconsistent."""


class SourceExistsError(SourceStoreError):
    """The id is already recorded; the store is append-only."""


def safe_paper_id(source_id: str) -> str:
    """Reduce an external id to a directory name that cannot escape ``<root>``.

    The mapping is total and stable: every usable id yields a non-empty name
    with no path separators, no ``..`` segment and no absolute-path syntax. Two
    ids that differ only in punctuation collapse together, which is what makes a
    duplicate easy to spot instead of a silent second copy.
    """
    cleaned = _SAFE_ID_UNSAFE.sub("_", source_id.strip())
    cleaned = _SAFE_ID_COLLAPSE.sub("_", cleaned)
    cleaned = cleaned.strip("._-")
    if not cleaned:
        raise SourceStoreError(f"id {source_id!r} has no characters usable in a path")
    return cleaned


def sha256_bytes(raw: bytes) -> str:
    """SHA-256 of ``raw``, lowercase hex — the provenance digest.

    A provenance digest describes an **artifact**, so it is taken over the bytes
    exactly as they arrived: the e-print body a caller downloaded, or the bytes
    read from a ``.tex`` file. No decoding, no newline normalisation, no
    re-encoding. Two files that differ only in CRLF vs LF are two artifacts and
    must not share a digest.
    """
    return hashlib.sha256(raw).hexdigest()


def sha256_text(text: str) -> str:
    """SHA-256 of ``text`` encoded as UTF-8, lowercase hex.

    For hashing *derived text* (a rendered preview, a normalised comparison).
    Never use it for provenance: the artifact's digest is
    :func:`sha256_bytes` over what was received.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_labels(tex: str) -> list[str]:
    """Return every label command's argument, in document order, deduplicated.

    Deterministic on purpose: no TeX parsing beyond the label command, and no
    sorting — the order labels appear in the source is information (it is the
    order the reader meets them).
    """
    seen: set[str] = set()
    labels: list[str] = []
    for match in _LABEL_PATTERN.finditer(tex):
        label = match.group(1).strip()
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return labels


def _toml_string(value: str) -> str:
    """Encode ``value`` as a TOML basic string, escaping what TOML requires."""
    out: list[str] = [_QUOTE]
    for char in value:
        escape = _ESCAPES.get(char)
        if escape is not None:
            out.append(escape)
        elif ord(char) < _CONTROL_MAX or ord(char) == _DEL:
            # DEL is not "a control below 0x20", and TOML rejects it raw.
            out.append(f"{_BACKSLASH}u{ord(char):04X}")
        else:
            out.append(char)
    out.append(_QUOTE)
    return "".join(out)


def _toml_string_array(values: Iterable[str]) -> str:
    """Render a string array on one line, in the order given."""
    return "[" + ", ".join(_toml_string(value) for value in values) + "]"


_DIGITS = frozenset("0123456789abcdef")


def _require_digest(value: object, field_name: str) -> str:
    """Accept a lowercase SHA-256 hex digest and nothing else.

    The digest is the whole point of the record, so it is validated where it is
    stored rather than where it is compared: a digest that cannot be hex is a
    bug in the writer, and writing it would make every later check meaningless.
    """
    if not isinstance(value, str) or len(value) != 64 or any(c not in _DIGITS for c in value):
        raise SourceStoreError(f"{field_name} must be lowercase sha256 hex: {value!r}")
    return value


def _require_text(value: object, field_name: str) -> str:
    """Accept a non-empty string with something other than whitespace in it."""
    if not isinstance(value, str) or not value.strip():
        raise SourceStoreError(f"{field_name} must be a non-empty str")
    return value


def _validate_local_pdf(self, tex_values, pdf_values):
    if any(value is not None for value in tex_values):
        raise SourceStoreError("a local_pdf source cannot carry tex_sha256/tex_path")
    missing = [name for name, value in zip(_PDF_KEYS, pdf_values, strict=True) if value is None]
    if missing:
        raise SourceStoreError(f"a local_pdf source needs {', '.join(missing)}")
    _require_digest(self.pdf_sha256, "source pdf_sha256")
    _require_digest(self.png_sha256, "source png_sha256")
    if not isinstance(self.page_count, int) or self.page_count < 1:
        raise SourceStoreError("source page_count must be a positive int")
    if not isinstance(self.page, int) or not 1 <= self.page <= self.page_count:
        raise SourceStoreError(f"source page must be in 1..{self.page_count}, got {self.page!r}")
    _require_text(self.pdf_path, "source pdf_path")
    _require_text(self.png_path, "source png_path")


@dataclass(frozen=True, slots=True)
class SourceRecord:
    """One row of ``sources.toml``: where a paper came from and what it contains.

    A source is either text-shaped (``local_tex``/``arxiv``: a ``.tex`` file and
    its digest) or page-shaped (``local_pdf``: the PDF's digest, one rendered
    page and that render's digest). The two shapes share the identity fields and
    nothing else, and the constructor refuses a record that mixes them: a block
    claiming both a ``.tex`` and a PDF would leave every later check guessing
    which artifact it is about.
    """

    id: str
    kind: str
    title: str
    tex_sha256: str | None = None
    tex_path: str | None = None
    added_at: str = ""
    labels: tuple[str, ...] = ()
    page_count: int | None = None
    page: int | None = None
    pdf_sha256: str | None = None
    png_sha256: str | None = None
    pdf_path: str | None = None
    png_path: str | None = None
    #: Who vouched for the title/DOI (``crossref``/``arxiv``/``user_supplied_pdf``);
    #: only a provenance-verified ``local_pdf`` carries it.
    provider: str | None = None
    #: Set when the stored PDF is the cited page alone, cut from a longer PDF
    #: (see ``pdf.WHOLE_MAX_PAGES``): the whole file's sha256. ``page`` and
    #: ``page_count`` stay the whole file's; ``pdf_sha256`` is the stored file's.
    cut_from_sha256: str | None = None

    @property
    def stored_page(self) -> int | None:
        """``page`` as numbered in the stored PDF: 1 when only that page was kept."""
        return 1 if self.cut_from_sha256 is not None else self.page

    def __post_init__(self) -> None:
        if self.kind not in SOURCE_KINDS:
            allowed = ", ".join(sorted(SOURCE_KINDS))
            raise SourceStoreError(f"unknown kind {self.kind!r}; expected one of: {allowed}")
        for field_name in ("id", "title", "added_at"):
            _require_text(getattr(self, field_name), f"source {field_name}")
        if not isinstance(self.labels, tuple) or not all(
            isinstance(label, str) and label for label in self.labels
        ):
            raise SourceStoreError("source labels must be a tuple of non-empty strings")

        self._check_pdf_extras()
        tex_values = (self.tex_sha256, self.tex_path)
        pdf_values = (
            self.page_count,
            self.page,
            self.pdf_sha256,
            self.png_sha256,
            self.pdf_path,
            self.png_path,
        )
        if self.kind == "local_pdf":
            _validate_local_pdf(self, tex_values, pdf_values)
        else:
            if any(value is not None for value in pdf_values):
                raise SourceStoreError(
                    f"a {self.kind} source cannot carry "
                    "page/pdf_sha256/png_sha256/pdf_path/png_path"
                )
            _require_digest(self.tex_sha256, "source tex_sha256")
            _require_text(self.tex_path, "source tex_path")

    def _check_pdf_extras(self) -> None:
        """The optional keys only a ``local_pdf`` source may carry."""
        if self.provider is not None:
            if self.kind != "local_pdf":
                raise SourceStoreError("only a local_pdf source can carry a provider")
            _require_text(self.provider, "source provider")
        if self.cut_from_sha256 is not None:
            if self.kind != "local_pdf":
                raise SourceStoreError("only a local_pdf source can be cut from a longer PDF")
            _require_digest(self.cut_from_sha256, "source cut_from_sha256")

    # ---- field order per kind -------------------------------------------

    def _core_lines(self) -> list[str]:
        return [
            "[[source]]",
            f"id = {toml_string(self.id)}",
            f"kind = {toml_string(self.kind)}",
            f"title = {toml_string(self.title)}",
        ]

    def _tail_lines(self) -> list[str]:
        return [
            f"added_at = {toml_string(self.added_at)}",
            f"labels = {toml_string_array(self.labels)}",
        ]

    def to_toml_block(self) -> str:
        """Render this record as a ``[[source]]`` block, keys in a fixed order.

        The order is fixed per kind, not by the dataclass field order: a block's
        bytes must not depend on which optional field a caller happened to pass,
        so a reader comparing two ledgers sees the same shape for the same kind.
        """
        lines = self._core_lines()
        if self.kind == "local_pdf":
            lines.extend(
                [
                    f"page_count = {self.page_count}",
                    f"page = {self.page}",
                    f"pdf_sha256 = {toml_string(self.pdf_sha256)}",
                    f"png_sha256 = {toml_string(self.png_sha256)}",
                    f"pdf_path = {toml_string(self.pdf_path)}",
                    f"png_path = {toml_string(self.png_path)}",
                ]
            )
            if self.provider is not None:
                lines.append(f"provider = {toml_string(self.provider)}")
            if self.cut_from_sha256 is not None:
                lines.append(f"cut_from_sha256 = {toml_string(self.cut_from_sha256)}")
        else:
            lines.extend(
                [
                    f"tex_sha256 = {toml_string(self.tex_sha256)}",
                    f"tex_path = {toml_string(self.tex_path)}",
                ]
            )
        lines.extend(self._tail_lines())
        return chr(10).join(lines) + chr(10)

    def to_dict(self) -> dict[str, object]:
        """Plain mapping form, for reporting and tests."""
        payload: dict[str, object] = {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
        }
        if self.kind == "local_pdf":
            payload.update(
                {
                    "page_count": self.page_count,
                    "page": self.page,
                    "pdf_sha256": self.pdf_sha256,
                    "png_sha256": self.png_sha256,
                    "pdf_path": self.pdf_path,
                    "png_path": self.png_path,
                }
            )
        else:
            payload.update({"tex_sha256": self.tex_sha256, "tex_path": self.tex_path})
        if self.provider is not None:
            payload["provider"] = self.provider
        if self.cut_from_sha256 is not None:
            payload["cut_from_sha256"] = self.cut_from_sha256
        payload.update({"added_at": self.added_at, "labels": list(self.labels)})
        return payload

    def requires(self) -> tuple[str, ...]:
        """The keys a block of this record's kind must carry on disk."""
        if self.kind == "local_pdf":
            return _CORE_KEYS + _PDF_KEYS
        return _CORE_KEYS + _TEX_KEYS


@dataclass(frozen=True, slots=True)
class SymbolEntry:
    """One row of a paper's ``symbols.toml``: a symbol, its unit, its meaning.

    The unit is a **string**, not a parsed unit: ``symbols.toml`` is what the
    human approves, and approval is over bytes. Parsing happens when the table
    is validated, so an unparsable unit is refused then rather than stored.
    """

    name: str
    unit: str
    description: str

    def __post_init__(self) -> None:
        for field_name in ("name", "unit", "description"):
            _require_text(getattr(self, field_name), f"symbol {field_name}")
        if any(c in self.name for c in " \t" + chr(10)):
            raise SourceStoreError(f"symbol name may not contain whitespace: {self.name!r}")

    def to_toml_block(self) -> str:
        """Render one ``[[symbol]]`` block, keys in a fixed order."""
        return chr(10).join(
            [
                "[[symbol]]",
                f"name = {toml_string(self.name)}",
                f"unit = {toml_string(self.unit)}",
                f"description = {toml_string(self.description)}",
            ]
        ) + chr(10)


def _validate_crop_fields(self):
    crop = (self.crop_bbox, self.crop_scale, self.crop_sha256)
    if any(value is not None for value in crop):
        if any(value is None for value in crop):
            raise SourceStoreError("equation crop needs crop_bbox, crop_scale and crop_sha256")
        try:
            object.__setattr__(self, "crop_bbox", pdf.validate_bbox(self.crop_bbox))
            object.__setattr__(self, "crop_scale", pdf.validate_scale(self.crop_scale))
        except pdf.PdfError as exc:
            raise SourceStoreError(f"equation {exc}") from exc
        _require_digest(self.crop_sha256, "equation crop_sha256")


def _validate_symbol_pairs(self):
    if not isinstance(self.symbols, tuple) or not self.symbols:
        raise SourceStoreError("equation symbols must be a non-empty tuple of (name, unit)")
    seen: set[str] = set()
    for entry in self.symbols:
        if not (isinstance(entry, tuple) and len(entry) == 2):
            raise SourceStoreError("equation symbols must be (name, unit) pairs")
        name, unit = entry
        _require_text(name, "equation symbol name")
        _require_text(unit, f"equation unit for {name!r}")
        if name in seen:
            raise SourceStoreError(f"equation symbol {name!r} is listed twice")
        seen.add(name)


@dataclass(frozen=True, slots=True)
class EquationRecord:
    """One approved equation: the locked entry that Base B compares.

    Every field here is provenance. ``sympy_srepr`` is the canonical form — the
    thing a later consumer compares and the reason a re-parse of ``latex`` would
    not have to agree — and ``sympy_latex`` is display only. The three digests
    bind the entry to the artifacts a reviewer can re-derive: the PDF, the page
    render that was looked at, and the symbol table that was approved with it.

    A record with an ``approved_by`` is locked; one without cannot be written to
    the ledger at all (see :meth:`SourceStore.append_equation`).
    """

    id: str
    source: str
    label: str
    latex: str
    sympy_srepr: str
    sympy_latex: str
    page: int
    symbols: tuple[tuple[str, str], ...]
    symbols_path: str
    symbols_sha256: str
    pdf_sha256: str
    png_sha256: str
    approved_by: str
    approved_at: str
    receipt_path: str
    receipt_sha256: str
    crop_bbox: tuple[float, float, float, float] | None = None
    crop_scale: float | None = None
    crop_sha256: str | None = None

    def __post_init__(self) -> None:
        _validate_crop_fields(self)
        if self.id != f"{self.source}#{self.label}":
            raise SourceStoreError(
                f"equation id {self.id!r} must be '<source>#<label>', "
                f"got source {self.source!r} and label {self.label!r}"
            )
        for field_name in (
            "id",
            "source",
            "label",
            "latex",
            "sympy_srepr",
            "sympy_latex",
            "symbols_path",
            "approved_by",
            "approved_at",
            "receipt_path",
        ):
            _require_text(getattr(self, field_name), f"equation {field_name}")
        for field_name in ("symbols_sha256", "pdf_sha256", "png_sha256", "receipt_sha256"):
            _require_digest(getattr(self, field_name), f"equation {field_name}")
        if not isinstance(self.page, int) or self.page < 1:
            raise SourceStoreError(f"equation page must be a positive int, got {self.page!r}")
        _validate_symbol_pairs(self)

    def to_toml_block(self) -> str:
        """Render one ``[[equation]]`` block, keys in a fixed order."""
        # Each pair is its own inline array: ``[["P", "W"], ["rho", "kg/m^3"]]``.
        # A flat list would parse back as one array of four strings, a shape no
        # reader can tell from a malformed table.
        symbol_pairs = (
            "["
            + ", ".join(
                f"[{toml_string(name)}, {toml_string(unit)}]" for name, unit in self.symbols
            )
            + "]"
        )
        crop_lines = []
        if self.crop_bbox is not None:
            # repr(float) round-trips exactly and is valid TOML for finite values.
            crop_lines = [
                f"crop_bbox = [{', '.join(repr(v) for v in self.crop_bbox)}]",
                f"crop_scale = {self.crop_scale!r}",
                f"crop_sha256 = {toml_string(self.crop_sha256)}",
            ]
        return chr(10).join(
            [
                "[[equation]]",
                f"id = {toml_string(self.id)}",
                f"source = {toml_string(self.source)}",
                f"label = {toml_string(self.label)}",
                f"latex = {toml_string(self.latex)}",
                f"sympy_srepr = {toml_string(self.sympy_srepr)}",
                f"sympy_latex = {toml_string(self.sympy_latex)}",
                f"page = {self.page}",
                f"symbols = {symbol_pairs}",
                f"symbols_path = {toml_string(self.symbols_path)}",
                f"symbols_sha256 = {toml_string(self.symbols_sha256)}",
                f"pdf_sha256 = {toml_string(self.pdf_sha256)}",
                f"png_sha256 = {toml_string(self.png_sha256)}",
                f"approved_by = {toml_string(self.approved_by)}",
                f"approved_at = {toml_string(self.approved_at)}",
                f"receipt_path = {toml_string(self.receipt_path)}",
                f"receipt_sha256 = {toml_string(self.receipt_sha256)}",
                *crop_lines,
            ]
        ) + chr(10)

    def to_dict(self) -> dict[str, object]:
        """Plain mapping form, for reporting and tests."""
        return {
            "id": self.id,
            "source": self.source,
            "label": self.label,
            "latex": self.latex,
            "sympy_srepr": self.sympy_srepr,
            "sympy_latex": self.sympy_latex,
            "page": self.page,
            "symbols": [list(pair) for pair in self.symbols],
            "symbols_path": self.symbols_path,
            "symbols_sha256": self.symbols_sha256,
            "pdf_sha256": self.pdf_sha256,
            "png_sha256": self.png_sha256,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "receipt_path": self.receipt_path,
            "receipt_sha256": self.receipt_sha256,
        } | (
            {}
            if self.crop_bbox is None
            else {
                "crop_bbox": list(self.crop_bbox),
                "crop_scale": self.crop_scale,
                "crop_sha256": self.crop_sha256,
            }
        )


toml_string = _toml_string
toml_string_array = _toml_string_array
