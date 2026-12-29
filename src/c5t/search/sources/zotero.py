"""Zotero as the read-only PDF library: lists items and their PDFs, never writes to Zotero.

Zotero keeps a lock on zotero.sqlite while it runs, and c5t must never change it, so the file is
copied to a temporary folder and the copy is opened read-only (`mode=ro`). Items in the trash
are left out. For a PDF, `doc_sha256` is computed from the file in Zotero's storage folder, so a
locked source can name the exact document it came from. Library items are leads, like search
candidates: a person still checks and locks a source.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .candidate import Candidate

FIELDS = ("title", "DOI", "date", "url", "publicationTitle")
SQL_FIELDS = """
SELECT i.itemID, i.key, f.fieldName, v.value
FROM items i
JOIN itemData d ON d.itemID = i.itemID
JOIN fields f ON f.fieldID = d.fieldID
JOIN itemDataValues v ON v.valueID = d.valueID
WHERE i.itemID NOT IN (SELECT itemID FROM deletedItems)
"""
SQL_PDFS = """
SELECT a.parentItemID, i.key, a.path FROM itemAttachments a JOIN items i ON i.itemID = a.itemID
WHERE a.contentType = 'application/pdf' AND a.itemID NOT IN (SELECT itemID FROM deletedItems)
"""
SQL_CREATORS = """
SELECT ic.itemID, c.lastName FROM itemCreators ic JOIN creators c ON c.creatorID = ic.creatorID
ORDER BY ic.itemID, ic.orderIndex
"""


@dataclass
class LibraryItem:
    key: str
    title: str = ""
    doi: str | None = None
    year: int | None = None
    url: str | None = None
    venue: str | None = None
    authors: list[str] = field(default_factory=list)
    pdfs: list[Path] = field(default_factory=list)

    def candidate(self) -> Candidate:
        return Candidate(self.title or self.key, self.authors, self.year, self.doi,
                         venue=self.venue, url=self.url, found_by=["zotero"])  # fmt: skip


def default_db() -> Path:
    return Path.home() / "Zotero" / "zotero.sqlite"


def read_library(db: Path) -> list[LibraryItem]:
    """Every item that is not in the trash, with authors and PDF paths, from a read-only copy."""
    if not db.is_file():
        raise FileNotFoundError(f"no Zotero database at {db}")
    storage = db.parent / "storage"
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "zotero.sqlite"
        shutil.copyfile(db, copy)
        con = sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)
        try:
            items = _items(con)
            _add_creators(con, items)
            _add_pdfs(con, items, storage)
        finally:
            con.close()
    return sorted((it for it in items.values() if it.title), key=lambda it: it.key)


def _items(con: sqlite3.Connection) -> dict[int, LibraryItem]:
    items: dict[int, LibraryItem] = {}
    for item_id, key, name, value in con.execute(SQL_FIELDS):
        it = items.setdefault(item_id, LibraryItem(key))
        if name == "title":
            it.title = " ".join(str(value).split())
        elif name == "DOI":
            it.doi = str(value).strip()
        elif name == "date":
            it.year = _year(str(value))
        elif name == "url":
            it.url = str(value)
        elif name == "publicationTitle":
            it.venue = str(value)
    return items


def _year(text: str) -> int | None:
    digits = "".join(c if c.isdigit() else " " for c in text).split()
    return next((int(d) for d in digits if len(d) == 4), None)


def _add_creators(con: sqlite3.Connection, items: dict[int, LibraryItem]) -> None:
    for item_id, last in con.execute(SQL_CREATORS):
        if item_id in items and last:
            items[item_id].authors.append(str(last))


def _add_pdfs(con: sqlite3.Connection, items: dict[int, LibraryItem], storage: Path) -> None:
    for parent, key, path in con.execute(SQL_PDFS):
        if parent in items and path:
            items[parent].pdfs.append(_pdf_path(str(path), key, storage))


def _pdf_path(path: str, key: str, storage: Path) -> Path:
    """'storage:file.pdf' lives in storage/<attachment key>/; anything else is a linked file."""
    if path.startswith("storage:"):
        return storage / key / path.removeprefix("storage:")
    return Path(path)


def doc_sha256(pdf: Path) -> str:
    h = hashlib.sha256()
    with pdf.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def find(items: list[LibraryItem], query: str = "", doi: str = "") -> list[LibraryItem]:
    words = query.lower().split()
    out = []
    for it in items:
        if doi and (it.doi or "").lower() != doi.lower():
            continue
        if all(w in it.title.lower() or w in " ".join(it.authors).lower() for w in words):
            out.append(it)
    return out
