"""Describe one file for an index: size, date, sha256, title and its sections."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

from c5t.search.index.sections import (
    Section,
    ToolMissingError,
    kind_of,
    pdf_sections,
    text_sections,
)
from c5t.search.index.words import keywords

TEXT_LIMIT = 2_000_000


@dataclass
class Entry:
    """One indexed file; sections are empty for binaries and files over the size limit."""

    path: str
    kind: str
    size: int
    mtime_ns: int
    sha256: str
    title: str
    words: list[str]
    sections: list[Section] = field(default_factory=list)
    note: str = ""

    def as_dict(self) -> dict:
        """JSON-ready form."""
        return asdict(self)


def sha256_file(path: Path) -> str:
    """sha256 of a file, read in 1 MiB chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_entry(path: Path, rel: str, max_bytes: int) -> Entry:
    """Read path (rel is its path inside the root) into an Entry."""
    stat = path.stat()
    kind = kind_of(path)
    if stat.st_size > max_bytes:
        return Entry(
            rel,
            kind,
            stat.st_size,
            stat.st_mtime_ns,
            "",
            path.name,
            keywords(rel, 10),
            note="over the size limit: not hashed, not read",
        )
    entry = Entry(
        rel,
        kind,
        stat.st_size,
        stat.st_mtime_ns,
        sha256_file(path),
        path.name,
        keywords(rel.replace("/", " "), 10),
    )
    _read_sections(path, entry)
    return entry


def _read_sections(path: Path, entry: Entry) -> None:
    if entry.kind == "pdf":
        try:
            entry.sections = pdf_sections(path)
        except ToolMissingError:
            entry.note = "pdf pages not read: pypdfium2 missing"
        except Exception as exc:
            entry.note = f"pdf not readable: {type(exc).__name__}"
    elif entry.kind != "binary" and entry.size <= TEXT_LIMIT:
        text = path.read_text(encoding="utf-8", errors="replace")
        entry.sections = text_sections(text, entry.kind)
    if entry.sections:
        first = entry.sections[0].title
        entry.title = first or entry.title
        all_words = " ".join(" ".join(s.words) for s in entry.sections)
        entry.words = sorted(set(entry.words) | set(keywords(all_words, 40)))
