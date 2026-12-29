"""Zotero as the PDF library, read-only (plan F2 item 4).

Reads a local Zotero data directory (``zotero.sqlite`` plus ``storage/``) and lists
the library's items with their stored PDF. The paper pack computes each PDF's
sha256 and page count; ``c5t-paper add --pdf <path> --page N`` takes it from
there. Nothing here writes to Zotero: the database is opened ``mode=ro`` and
``immutable=1`` (Zotero holds an exclusive lock while it runs, and immutable
skips locking), so a listing taken while Zotero writes may be a moment stale.

Written against Zotero's documented schema (``items``, ``itemTypes``,
``itemData``/``itemDataValues``/``fields``, ``itemAttachments``,
``deletedItems``) and checked only on offline test databases: a real Zotero
install still has to confirm it.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from . import pdf

#: Zotero's default data directory on every platform.
DEFAULT_DIR = Path.home() / "Zotero"

#: Item types that are not library entries of their own.
_CHILD_TYPES = ("attachment", "note", "annotation")

#: ``itemAttachments.linkMode`` values whose file lives in ``storage/<key>/``.
_IMPORTED = (0, 1)  # imported_file, imported_url

#: ``linkMode`` of a file linked from elsewhere on disk (absolute ``path``).
_LINKED_FILE = 2


class ZoteroError(ValueError):
    """The data directory or its database cannot be read."""


@dataclass(frozen=True)
class ZoteroItem:
    """One library entry and the first PDF attached to it, if any."""

    key: str
    title: str
    doi: str | None
    year: str | None
    pdf: Path | None


def _table(db: sqlite3.Connection, combined: str, plain: str) -> str:
    """Zotero 7 adds ``*Combined`` views (built-in plus custom); older versions lack them."""
    found = db.execute(
        "SELECT 1 FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')", (combined,)
    ).fetchone()
    return combined if found else plain


def _pdf_path(data_dir: Path, key: str, link_mode: int, path: str | None) -> Path | None:
    """Where an attachment's file is on disk; ``None`` when it cannot be placed safely."""
    if not path:
        return None
    if link_mode in _IMPORTED and path.startswith("storage:"):
        folder = (data_dir / "storage" / key).resolve()
        target = (folder / path.removeprefix("storage:")).resolve()
        return target if target.parent == folder else None
    if link_mode == _LINKED_FILE and Path(path).is_absolute():
        return Path(path)
    return None  # e.g. "attachments:..." is relative to a base directory set in Zotero's prefs


def read_library(data_dir: Path) -> list[ZoteroItem]:
    """Every non-trashed library entry, in ``itemID`` order."""
    database = data_dir / "zotero.sqlite"
    if not database.is_file():
        raise ZoteroError(f"no Zotero database at {database}")
    try:
        uri = f"{database.as_uri()}?mode=ro&immutable=1"
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
            return _items(db, data_dir)
    except sqlite3.Error as exc:
        raise ZoteroError(f"cannot read {database}: {exc}") from exc


def _items(db: sqlite3.Connection, data_dir: Path) -> list[ZoteroItem]:
    # Choose complete, static queries for the two Zotero schema variants.
    items_sql = (
        "SELECT i.itemID, i.key FROM items i JOIN itemTypesCombined t "
        "ON t.itemTypeID = i.itemTypeID "
        "WHERE t.typeName NOT IN (?, ?, ?) "
        "AND i.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY i.itemID"
        if _table(db, "itemTypesCombined", "itemTypes") == "itemTypesCombined"
        else "SELECT i.itemID, i.key FROM items i JOIN itemTypes t "
        "ON t.itemTypeID = i.itemTypeID "
        "WHERE t.typeName NOT IN (?, ?, ?) "
        "AND i.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY i.itemID"
    )
    fields_sql = (
        "SELECT f.fieldName, v.value FROM itemData d "
        "JOIN itemDataValues v ON v.valueID = d.valueID "
        "JOIN fieldsCombined f ON f.fieldID = d.fieldID WHERE d.itemID = ?"
        if _table(db, "fieldsCombined", "fields") == "fieldsCombined"
        else "SELECT f.fieldName, v.value FROM itemData d "
        "JOIN itemDataValues v ON v.valueID = d.valueID "
        "JOIN fields f ON f.fieldID = d.fieldID WHERE d.itemID = ?"
    )
    rows = db.execute(items_sql, _CHILD_TYPES).fetchall()
    items = []
    for item_id, key in rows:
        values = dict(db.execute(fields_sql, (item_id,)).fetchall())
        attachment = db.execute(
            "SELECT ai.key, a.linkMode, a.path FROM itemAttachments a "
            "JOIN items ai ON ai.itemID = a.itemID "
            "WHERE a.parentItemID = ? AND a.contentType = 'application/pdf' "
            "AND a.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY a.itemID LIMIT 1",
            (item_id,),
        ).fetchone()
        date = str(values.get("date") or "")
        items.append(
            ZoteroItem(
                key=key,
                title=str(values.get("title") or ""),
                doi=values.get("DOI") or None,
                year=date[:4] if date[:4].isdigit() else None,
                pdf=None if attachment is None else _pdf_path(data_dir, *attachment),
            )
        )
    return items


def add_parser(subparsers: argparse._SubParsersAction) -> None:
    """The ``zotero`` subcommand: list the library, read-only."""
    command = subparsers.add_parser(
        "zotero", help="list a local Zotero library's items and PDFs (read-only)"
    )
    command.add_argument("--data-dir", type=Path, default=DEFAULT_DIR, help="Zotero data dir")
    command.add_argument("--key", default=None, help="only this item key")


def _print_items(items):
    for item in items:
        print(f"{item.key}  {item.year or '----'}  {item.title}")
        if item.doi:
            print(f"  doi:    {item.doi}")
        print(f"  pdf:    {item.pdf or '(none)'}")
        if item.pdf is not None and item.pdf.is_file():
            try:
                inspected = pdf.inspect_pdf(item.pdf.read_bytes())
            except (pdf.PdfError, OSError) as exc:
                print(f"  error:  {exc}")
                continue
            print(f"  sha256: {inspected.sha256}  pages: {inspected.page_count}")
            print(f"  add:    c5t-paper add --pdf {os.fspath(item.pdf)!r} --page N ...")


def run(data_dir: Path, key: str | None) -> int:
    """Print each item; for a PDF on disk, its sha256 and page count. Exit 0, or 2 on error."""
    try:
        items = [item for item in read_library(data_dir) if key in (None, item.key)]
    except ZoteroError as exc:
        print(f"c5t-paper: {exc}", file=sys.stderr)
        return 2
    if key is not None and not items:
        print(f"c5t-paper: no item {key!r} in {data_dir}", file=sys.stderr)
        return 2
    _print_items(items)
    return 0
