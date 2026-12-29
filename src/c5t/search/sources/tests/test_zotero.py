"""Tests for the Zotero reader: items, authors and PDFs from a copy; the real file never changes."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from c5t.search.sources import zotero
from c5t.search.sources.cli import main

SCHEMA = """
CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT, itemTypeID INT, libraryID INT);
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value);
CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT);
CREATE TABLE itemAttachments (itemID INT, parentItemID INT, contentType TEXT, path TEXT);
CREATE TABLE deletedItems (itemID INT);
CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT);
CREATE TABLE itemCreators (itemID INT, creatorID INT, orderIndex INT);
"""


def make_library(root: Path) -> Path:
    db = root / "zotero.sqlite"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    fields = {"title": 1, "DOI": 2, "date": 3, "url": 4, "publicationTitle": 5}
    con.executemany("INSERT INTO fields VALUES (?, ?)", [(v, k) for k, v in fields.items()])
    rows = [
        (
            1,
            "AAAA1111",
            {"title": "Fundamentals of   Physics", "DOI": "10.1000/xyz", "date": "2014-05"},
        ),
        (2, "BBBB2222", {"title": "Electric Circuits", "date": "Spring 2019"}),
        (3, "CCCC3333", {"title": "Trashed book"}),
    ]
    vid = 0
    for item_id, key, data in rows:
        con.execute("INSERT INTO items VALUES (?, ?, 2, 1)", (item_id, key))
        for name, value in data.items():
            vid += 1
            con.execute("INSERT INTO itemDataValues VALUES (?, ?)", (vid, value))
            con.execute("INSERT INTO itemData VALUES (?, ?, ?)", (item_id, fields[name], vid))
    con.execute("INSERT INTO items VALUES (10, 'PDFKEY01', 3, 1)")
    con.execute(
        "INSERT INTO itemAttachments VALUES (10, 1, 'application/pdf', 'storage:halliday.pdf')"
    )
    con.execute("INSERT INTO deletedItems VALUES (3)")
    con.execute("INSERT INTO creators VALUES (1, 'David', 'Halliday'), (2, 'Robert', 'Resnick')")
    con.execute("INSERT INTO itemCreators VALUES (1, 2, 1), (1, 1, 0)")
    con.commit()
    con.close()
    (root / "storage" / "PDFKEY01").mkdir(parents=True)
    (root / "storage" / "PDFKEY01" / "halliday.pdf").write_bytes(b"%PDF-1.4 test")
    return db


def test_reads_items_authors_pdfs_and_skips_trash(tmp_path: Path) -> None:
    db = make_library(tmp_path)
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    items = zotero.read_library(db)
    assert [it.key for it in items] == ["AAAA1111", "BBBB2222"]
    phys = items[0]
    assert phys.title == "Fundamentals of Physics" and phys.year == 2014
    assert phys.authors == ["Halliday", "Resnick"]
    assert phys.pdfs == [tmp_path / "storage" / "PDFKEY01" / "halliday.pdf"]
    assert items[1].year == 2019 and items[1].pdfs == []
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before  # never written
    assert phys.candidate().doi == "10.1000/xyz" and phys.candidate().found_by == ["zotero"]


def test_find_and_hash(tmp_path: Path) -> None:
    items = zotero.read_library(make_library(tmp_path))
    assert [i.key for i in zotero.find(items, "halliday physics")] == ["AAAA1111"]
    assert [i.key for i in zotero.find(items, doi="10.1000/XYZ")] == ["AAAA1111"]
    pdf = items[0].pdfs[0]
    assert zotero.doc_sha256(pdf) == "sha256:" + hashlib.sha256(b"%PDF-1.4 test").hexdigest()


def test_cli(tmp_path: Path, capsys) -> None:
    db = make_library(tmp_path)
    assert main(["zotero", "--db", str(db), "--query", "circuits"]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["key"] == "BBBB2222"
    assert main(["zotero", "--db", str(db), "--doi", "10.1000/xyz", "--hash"]) == 0
    pdf = json.loads(capsys.readouterr().out)["items"][0]["pdfs"][0]
    assert pdf["exists"] and pdf["doc_sha256"].startswith("sha256:")
    assert main(["zotero", "--db", str(tmp_path / "none.sqlite")]) == 2
    with pytest.raises(FileNotFoundError):
        zotero.read_library(tmp_path / "none.sqlite")
