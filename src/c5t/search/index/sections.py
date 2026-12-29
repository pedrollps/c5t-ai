"""Split a file into findable sections (heading, function, PDF page, reference) with their words."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from c5t.search.index.words import keywords

TEXT_KINDS = {
    ".md": "markdown",
    ".txt": "text",
    ".py": "python",
    ".rs": "rust",
    ".tex": "tex",
    ".bib": "bibtex",
    ".toml": "text",
    ".csv": "text",
    ".json": "text",
    ".m": "text",
    ".c": "text",
    ".h": "text",
    ".yml": "text",
    ".yaml": "text",
    ".rst": "markdown",
}
PER_SECTION = 25
HEAD = {
    "markdown": re.compile(r"^#{1,6}\s+(.+)$"),
    "python": re.compile(r"^(?:async\s+)?(?:def|class)\s+(\w+)"),
    "rust": re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:fn|struct|enum|trait|impl)\s+(\w+)"),
    "tex": re.compile(r"^\\(?:chapter|section|subsection|subsubsection)\*?\{(.+?)\}"),
    "bibtex": re.compile(r"^@\w+\{([^,]+),"),
}
BIB_TITLE = re.compile(r"title\s*=\s*[{\"](.+?)[}\"]\s*,?\s*$", re.IGNORECASE)


class ToolMissingError(RuntimeError):
    """An optional reader (pypdfium2 for PDFs) is not installed."""


@dataclass(frozen=True)
class Section:
    """One findable part of a file: where it starts (line or page) and its words."""

    title: str
    unit: str  # "line" or "page"
    start: int
    words: tuple[str, ...]


def kind_of(path: Path) -> str:
    """markdown, python, ... for text files, pdf for PDFs, binary for the rest."""
    if path.suffix.lower() == ".pdf":
        return "pdf"
    return TEXT_KINDS.get(path.suffix.lower(), "binary")


def text_sections(text: str, kind: str) -> list[Section]:
    """Sections of a text file: one per heading (or def/class), a first one for the top."""
    lines = text.splitlines()
    pattern = HEAD.get(kind)
    starts = [(1, lines[0].strip() if lines else "")]
    if pattern:
        starts += [
            (i + 1, m.group(1).strip())
            for i, line in enumerate(lines)
            if (m := pattern.match(line)) and i > 0
        ]
    out = []
    for n, (start, title) in enumerate(starts):
        end = starts[n + 1][0] - 1 if n + 1 < len(starts) else len(lines)
        body = "\n".join(lines[start - 1 : end])
        if kind == "bibtex":
            title = _bib_title(body) or title
        out.append(
            Section(title[:120], "line", start, tuple(keywords(title + "\n" + body, PER_SECTION)))
        )
    return out


def _bib_title(body: str) -> str:
    for line in body.splitlines():
        if m := BIB_TITLE.search(line.strip()):
            return m.group(1)
    return ""


def pdf_pages(path: Path) -> list[str]:
    """The text of each page of a PDF, read with pypdfium2."""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise ToolMissingError("pypdfium2 is not installed") from exc
    doc = pdfium.PdfDocument(str(path))
    try:
        texts = []
        for page in doc:
            textpage = page.get_textpage()
            texts.append(textpage.get_text_bounded())
            textpage.close()
            page.close()
        return texts
    finally:
        doc.close()


def pdf_sections(path: Path) -> list[Section]:
    """One section per PDF page, titled by the page's first line."""
    out = []
    for number, text in enumerate(pdf_pages(path), start=1):
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        out.append(Section(first[:120], "page", number, tuple(keywords(text, PER_SECTION))))
    return out
