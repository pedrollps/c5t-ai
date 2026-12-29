"""Zotero as the PDF library, read-only (plan F2 item 4), on offline test databases.

The tables follow Zotero's schema (items, itemTypes, fields, itemData, itemDataValues,
itemAttachments, deletedItems; Zotero 7 adds the *Combined views). No real Zotero here:
a real install still has to confirm the schema.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pymupdf
import pytest

from c5t.verification.packs.paper import zotero
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main
from c5t.verification.packs.paper.sources import SourceStore, sha256_bytes

SCHEMA = """
CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INT, key TEXT, libraryID INT);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value);
CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT);
CREATE TABLE itemAttachments (
    itemID INTEGER PRIMARY KEY, parentItemID INT, linkMode INT, contentType TEXT, path TEXT
);
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
INSERT INTO itemTypes VALUES (1, 'book'), (2, 'journalArticle'), (3, 'attachment'), (4, 'note');
INSERT INTO fields VALUES (1, 'title'), (2, 'DOI'), (3, 'date');
"""

COMBINED = """
CREATE VIEW itemTypesCombined AS SELECT itemTypeID, typeName FROM itemTypes;
CREATE VIEW fieldsCombined AS SELECT fieldID, fieldName FROM fields;
"""


def _pdf(pages: int = 3) -> bytes:
    document = pymupdf.open()
    for number in range(pages):
        document.new_page().insert_text((72, 72), f"page {number + 1}")
    try:
        return document.tobytes()
    finally:
        document.close()


class Library:
    """A Zotero data directory built row by row."""

    def __init__(self, root: Path, *, combined: bool = False) -> None:
        self.dir = root / "Zotero"
        self.dir.mkdir()
        self.db = sqlite3.connect(self.dir / "zotero.sqlite")
        self.db.executescript(SCHEMA + (COMBINED if combined else ""))
        self.next_id = 1

    def item(self, key: str, type_id: int = 1, **fields: str) -> int:
        item_id = self.next_id
        self.next_id += 1
        self.db.execute("INSERT INTO items VALUES (?, ?, ?, 1)", (item_id, type_id, key))
        ids = {"title": 1, "DOI": 2, "date": 3}
        for name, value in fields.items():
            cursor = self.db.execute("INSERT INTO itemDataValues (value) VALUES (?)", (value,))
            self.db.execute(
                "INSERT INTO itemData VALUES (?, ?, ?)", (item_id, ids[name], cursor.lastrowid)
            )
        return item_id

    def attach(self, parent: int, key: str, *, mode: int = 0, path: str | None = None) -> int:
        item_id = self.item(key, type_id=3)
        self.db.execute(
            "INSERT INTO itemAttachments VALUES (?, ?, ?, 'application/pdf', ?)",
            (item_id, parent, mode, path),
        )
        return item_id

    def stored(self, parent: int, key: str, raw: bytes, name: str = "book.pdf") -> Path:
        folder = self.dir / "storage" / key
        folder.mkdir(parents=True)
        (folder / name).write_bytes(raw)
        self.attach(parent, key, path=f"storage:{name}")
        return folder / name

    def trash(self, item_id: int) -> None:
        self.db.execute("INSERT INTO deletedItems VALUES (?)", (item_id,))

    def close(self) -> Path:
        self.db.commit()
        self.db.close()
        return self.dir


@pytest.mark.parametrize("combined", [False, True], ids=["zotero6", "zotero7"])
def test_items_with_their_stored_pdf(tmp_path: Path, combined: bool) -> None:
    lib = Library(tmp_path, combined=combined)
    book = lib.item("BOOK0001", title="University Physics Volume 1", date="2016-09-19")
    path = lib.stored(book, "ATT00001", _pdf())
    lib.item("ART00001", type_id=2, title="RC circuits", DOI="10.1/rc", date="n.d.")
    lib.item("NOTE0001", type_id=4)
    items = zotero.read_library(lib.close())
    assert items == [
        zotero.ZoteroItem("BOOK0001", "University Physics Volume 1", None, "2016", path.resolve()),
        zotero.ZoteroItem("ART00001", "RC circuits", "10.1/rc", None, None),
    ]


def test_trash_is_left_out(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    lib.trash(lib.item("GONE0001", title="trashed"))
    kept = lib.item("KEPT0001", title="kept")
    lib.trash(lib.attach(kept, "ATTGONE1", path="storage:x.pdf"))
    (item,) = zotero.read_library(lib.close())
    assert (item.key, item.pdf) == ("KEPT0001", None)


@pytest.mark.parametrize(
    ("mode", "path", "placed"),
    [
        (0, "storage:../../outside.pdf", False),
        (0, "storage:", False),
        (0, None, False),
        (2, "attachments:Books/b.pdf", False),
        (2, "relative/b.pdf", False),
        (3, "https://example.org/b.pdf", False),
    ],
)
def test_a_path_that_cannot_be_placed_is_none(
    tmp_path: Path, mode: int, path: str | None, placed: bool
) -> None:
    lib = Library(tmp_path)
    lib.attach(lib.item("ITEM0001", title="t"), "ATT00001", mode=mode, path=path)
    (item,) = zotero.read_library(lib.close())
    assert (item.pdf is not None) is placed


def test_a_linked_file_keeps_its_absolute_path(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    elsewhere = tmp_path / "books" / "b.pdf"
    lib.attach(lib.item("ITEM0001", title="t"), "ATT00001", mode=2, path=str(elsewhere))
    (item,) = zotero.read_library(lib.close())
    assert item.pdf == elsewhere


def test_reading_changes_nothing_even_while_zotero_holds_the_lock(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    lib.item("ITEM0001", title="t")
    data = lib.close()
    before = (data / "zotero.sqlite").read_bytes()
    holder = sqlite3.connect(data / "zotero.sqlite")
    holder.execute("PRAGMA locking_mode = EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        assert [item.key for item in zotero.read_library(data)] == ["ITEM0001"]
    finally:
        holder.rollback()
        holder.close()
    assert (data / "zotero.sqlite").read_bytes() == before


def test_no_database_or_a_broken_one_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(zotero.ZoteroError, match="no Zotero database"):
        zotero.read_library(tmp_path)
    (tmp_path / "zotero.sqlite").write_bytes(b"not a database, just bytes" * 100)
    with pytest.raises(zotero.ZoteroError, match="cannot read"):
        zotero.read_library(tmp_path)


class TestCommand:
    def test_lists_sha256_and_pages_then_add_takes_the_pdf(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        lib = Library(tmp_path)
        raw = _pdf(5)
        book = lib.item("BOOK0001", title="University Physics", date="2016")
        path = lib.stored(book, "ATT00001", raw)
        lib.item("ART00001", type_id=2, title="no pdf", DOI="10.1/x")
        data = lib.close()
        assert main(["zotero", "--data-dir", str(data)]) == EXIT_OK
        out = capsys.readouterr().out
        assert f"sha256: {sha256_bytes(raw)}  pages: 5" in out
        assert "doi:    10.1/x" in out and "pdf:    (none)" in out
        root = tmp_path / "corpus"
        add = ["add", "--root", str(root), "--id", "pdf:up1", "--pdf", str(path), "--page", "2"]
        assert main(add) == EXIT_OK
        assert SourceStore(root).read()[0].pdf_sha256 == sha256_bytes(raw)

    def test_one_key(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        lib = Library(tmp_path)
        lib.item("BOOK0001", title="first")
        lib.item("BOOK0002", title="second")
        data = lib.close()
        assert main(["zotero", "--data-dir", str(data), "--key", "BOOK0002"]) == EXIT_OK
        out = capsys.readouterr().out
        assert "second" in out and "first" not in out
        assert main(["zotero", "--data-dir", str(data), "--key", "NOPE"]) == EXIT_ERROR
        assert "no item 'NOPE'" in capsys.readouterr().err

    def test_a_missing_library_exits_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["zotero", "--data-dir", str(tmp_path)]) == EXIT_ERROR
        assert "no Zotero database" in capsys.readouterr().err

    def test_a_pdf_that_is_not_one_is_reported(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        lib = Library(tmp_path)
        lib.stored(lib.item("BOOK0001", title="t"), "ATT00001", b"<html>not a pdf</html>")
        assert main(["zotero", "--data-dir", str(lib.close())]) == EXIT_OK
        assert "error:  not a PDF" in capsys.readouterr().out

    def test_the_default_is_the_home_zotero_folder(self) -> None:
        assert Path.home() / "Zotero" == zotero.DEFAULT_DIR
