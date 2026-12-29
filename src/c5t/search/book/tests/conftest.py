"""A stand-in textbook PDF and a book.toml for the tests; paths saved in a temp file."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.search.book.tests.pdfmaker import make_pdf

BOOK = [
    [(72, 700, "Chapter 10 Capacitors"), (72, 650, "The charge follows (10.8) below.")],
    [
        (72, 720, "10.2 Charging"),
        (150, 650, "q(t) = C V (1 - exp(-t/RC))"),
        (500, 650, "(10.8)"),
        (150, 560, "i(t) = (V/R) exp(-t/RC)"),
        (500, 560, "(10.9)"),
        (72, 500, "where RC is the time constant."),
    ],
]
TWICE = [
    [(72, 720, "Mass spring damper"), (150, 650, "m x'' + b x' + k x = F"), (500, 650, "(3.1)")],
    [(72, 720, "Series RLC circuit"), (150, 650, "L q'' + R q' + q/C = V"), (500, 650, "(3.1)")],
]


@pytest.fixture(autouse=True)
def paths_file(tmp_path, monkeypatch):
    target = tmp_path / "cfg" / "book-paths.toml"
    monkeypatch.setenv("C5T_BOOK_PATHS", str(target))
    return target


@pytest.fixture
def book(tmp_path) -> Path:
    return make_pdf(tmp_path / "book.pdf", BOOK)


@pytest.fixture
def twice(tmp_path) -> Path:
    return make_pdf(tmp_path / "twice.pdf", TWICE)


def write_wants(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "book.toml"
    path.write_text(body, encoding="utf-8")
    return path


EQ108 = (
    '[[equation]]\nid = "BOOK-1"\nclaim_id = "FX-RC/q-closed-form"\nsource = "text"\n'
    'label = "eq. 10.8"\nlatex = "q(t) = C V (1 - e^{-t/RC})"\n'
)
