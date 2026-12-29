"""Find, crop and hand over equations from a stand-in textbook."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from c5t.search.book import paths, run
from c5t.search.book.cli import main
from c5t.search.book.locate import find, label_variants
from c5t.search.book.png import gray_png
from c5t.search.book.tests.conftest import EQ108, write_wants
from c5t.search.book.wants import WantsError, load


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_label_variants():
    assert label_variants("eq. 10.8")[0] == "(10.8)"
    assert label_variants("Equação 2.3")[0] == "(2.3)"
    assert label_variants("(4.12)")[:2] == ["(4.12)", "[4.12]"]


def test_png_round_trip():
    pixels = bytes(range(12))
    data = gray_png(3, 2, 6, pixels)
    raw = zlib.decompress(data[data.index(b"IDAT") + 4 : data.index(b"IEND") - 8])
    assert raw == b"\0" + pixels[0:3] + b"\0" + pixels[6:9]


def test_equation_number_beats_cross_reference(book):
    found = find(book, "eq. 10.8")
    assert found[0].page == 2 and "number at the right margin" in found[0].why
    assert [c.page for c in found] == [2, 1]
    left, _, right, _ = found[0].crop_box
    assert left < 150 and right > 520


def test_build_writes_crop_and_json(tmp_path, book):
    paths.remember("text", book)
    report = run.build(load(write_wants(tmp_path, EQ108)), tmp_path / "out")
    item = report["items"][0]
    assert item["status"] == "found" and item["page"] == 2
    crop = tmp_path / "out" / item["crop"]
    width, height = png_size(crop)
    assert width > 1000 and 30 < height < 120
    assert item["crop_sha256"] == paths.sha256_file(crop)
    saved = json.loads((tmp_path / "out" / "book-check.json").read_text("utf-8"))
    assert saved["format"] == "c5t.book.v1" and "The owner's eye" in saved["note"]


def test_same_crop_twice(tmp_path, book):
    paths.remember("text", book)
    wants = load(write_wants(tmp_path, EQ108))
    a = run.build(wants, tmp_path / "a")["items"][0]["crop_sha256"]
    b = run.build(wants, tmp_path / "b")["items"][0]["crop_sha256"]
    assert a == b


def test_ambiguous_then_pinned(tmp_path, twice):
    paths.remember("text", twice)
    body = '[[equation]]\nid = "E1"\nsource = "text"\nlabel = "(3.1)"\n'
    item = run.build(load(write_wants(tmp_path, body)), tmp_path / "o")["items"][0]
    assert item["status"] == "ambiguous" and item["also_on_pages"] == [2]
    pinned = run.build(load(write_wants(tmp_path, body + "page = 2\n")), tmp_path / "o")
    assert pinned["items"][0]["status"] == "found" and pinned["items"][0]["page"] == 2


def test_hint_picks_page(twice):
    found = find(twice, "(3.1)", hint=("RLC",))
    assert found[0].page == 2 and found[0].score > found[1].score


def test_extra_lines_widen_crop(book):
    one = find(book, "eq. 10.8")[0].crop_box
    two = find(book, "eq. 10.8", extra_lines=6)[0].crop_box
    assert two[1] < 600 < one[1]


def test_not_found(tmp_path, book):
    paths.remember("text", book)
    body = EQ108.replace("eq. 10.8", "eq. 7.7")
    report = run.build(load(write_wants(tmp_path, body)), tmp_path / "o")
    assert not report["items"] and "not found" in report["not_found"][0]["reason"]


def test_path_asked_once(tmp_path, book):
    asked = []
    wants = load(write_wants(tmp_path, EQ108))

    def ask(prompt):
        asked.append(prompt)
        return f'"{book}"'

    run.build(wants, tmp_path / "o", ask)
    run.build(wants, tmp_path / "o", ask)
    assert asked == ["PDF file for text: "]


def test_no_path_no_ask(tmp_path):
    report = run.build(load(write_wants(tmp_path, EQ108)), tmp_path / "o")
    assert "set-pdf" in report["not_found"][0]["reason"]


def test_pdf_changed_noted(tmp_path, book):
    paths.remember("text", book)
    book.write_bytes(book.read_bytes() + b"\n% edited\n")
    item = run.build(load(write_wants(tmp_path, EQ108)), tmp_path / "o")["items"][0]
    assert item["pdf_note"] == "PDF changed since its path was saved"


def test_pdf_gone(tmp_path, book):
    paths.remember("text", book)
    book.unlink()
    report = run.build(load(write_wants(tmp_path, EQ108)), tmp_path / "o")
    assert "is gone" in report["not_found"][0]["reason"]


def test_wants_errors(tmp_path):
    with pytest.raises(WantsError):
        load(write_wants(tmp_path, '[[equation]]\nid = "x"\n'))
    with pytest.raises(WantsError):
        load(write_wants(tmp_path, EQ108 + EQ108))
    with pytest.raises(WantsError):
        load(tmp_path / "missing.toml")


def test_paths_file_default(monkeypatch, tmp_path):
    monkeypatch.delenv("C5T_BOOK_PATHS")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert paths.paths_file() == tmp_path / "c5t" / "book-paths.toml"


def test_cli(tmp_path, book, capsys):
    conf = write_wants(tmp_path, EQ108)
    assert main(["find", "--config", str(conf), "--out", str(tmp_path / "o"), "--no-ask"]) == 1
    capsys.readouterr()
    assert main(["set-pdf", "text", str(book)]) == 0
    assert json.loads(capsys.readouterr().out)["sha256"]
    assert main(["where", "text"]) == 0
    assert json.loads(capsys.readouterr().out)["text"]["pdf"] == str(book.resolve())
    assert main(["find", "--config", str(conf), "--out", str(tmp_path / "o")]) == 0
    capsys.readouterr()
    assert main(["set-pdf", "text", str(tmp_path / "nope.pdf")]) == 2


def test_cli_tool_missing(tmp_path, book, monkeypatch, capsys):
    import builtins

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "pypdfium2":
            raise ImportError(name)
        return real(name, *a, **k)

    paths.remember("text", book)
    monkeypatch.setattr(builtins, "__import__", fake)
    conf = write_wants(tmp_path, EQ108)
    assert main(["find", "--config", str(conf), "--out", str(tmp_path / "o")]) == 3
