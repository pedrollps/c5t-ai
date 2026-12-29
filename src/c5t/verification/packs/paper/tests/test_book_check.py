"""The easier book check: find the printed number, crop it, compare on a screen, click."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from matplotlib import image as mpimg
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from c5t.verification.packs.paper import books, cli, compare, pdf, view
from c5t.verification.packs.paper.sources import SourceStore

LATEX = r"q = C \varepsilon \left(1 - e^{-\frac{t}{R C}}\right)"
SYMBOLS = """\
[[symbol]]
name = "q"
unit = "C"
description = "charge"

[[symbol]]
name = "varepsilon"
unit = "V"
description = "source voltage"

[[symbol]]
name = "t"
unit = "s"
description = "time"

[[symbol]]
name = "R"
unit = "ohm"
description = "resistance"

[[symbol]]
name = "C"
unit = "F"
description = "capacitance"
"""


def _book(pages: int = 3, number: str = "(10.8)", twice: bool = False) -> bytes:
    document = pymupdf.open()
    for index in range(pages):
        page = document.new_page(width=400, height=400)
        page.insert_text((50, 60), "Equation 10.8 is used in the text, with 10.8 volts.")
        if index == 1 or (twice and index == 2):
            page.insert_text((150, 200), "q = C e (1 - exp(-t / RC))")
            page.insert_text((330, 200), number)
        page.insert_text((50, 340), "110.8 is another number and 10.85 too")
    return document.tobytes()


class _Tty:
    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        raise AssertionError("nothing may be typed when there is a screen")


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_DATA_DIR", str(tmp_path / "data"))


@pytest.mark.parametrize("number", ["(10.8)", "10.8"])
def test_the_printed_number_leads_to_the_page_and_the_box(number: str) -> None:
    spot = pdf.find_equation(_book(number=number), "10.8")
    x0, y0, x1, y1 = spot.bbox
    assert spot.page == 2
    assert x0 < 150 and x1 > 345 and 180 < y0 < 192 and 200 < y1 < 215
    assert pdf.render_region(_book(number=number), 2, bbox=spot.bbox).raw.startswith(b"\x89PNG")


def test_a_number_printed_a_little_above_its_equation_is_found() -> None:
    document = pymupdf.open()
    page = document.new_page(width=400, height=400)
    page.insert_text((150, 200), "tau = RC")
    page.insert_text((330, 188), "10.9")
    spot = pdf.find_equation(document.tobytes(), "10.9")
    assert spot.bbox[0] < 150 and spot.bbox[3] > 200


@pytest.mark.parametrize(
    ("raw", "number", "why"),
    [
        (_book(), "10.7", "no page"),
        (_book(), " ", "empty"),
        (_book(twice=True), "10.8", "2, 3"),
        (b"%PDF-broken", "10.8", "cannot read"),
    ],
)
def test_no_single_answer_is_refused(raw: bytes, number: str, why: str) -> None:
    with pytest.raises(pdf.PdfError, match=why):
        pdf.find_equation(raw, number)


def test_a_number_with_nothing_beside_it_is_not_an_equation() -> None:
    document = pymupdf.open()
    document.new_page(width=400, height=400).insert_text((330, 200), "10.8")
    with pytest.raises(pdf.PdfError, match="no page"):
        pdf.find_equation(document.tobytes(), "10.8")


def _click(latex: str, x: float, y: float) -> list[bool]:
    figure = Figure(figsize=(14, 6.5))
    canvas = FigureCanvasAgg(figure)
    answers: list[bool] = []
    raw = _book()
    crop = pdf.render_region(raw, 2, bbox=pdf.find_equation(raw, "10.8").bbox)
    buttons = compare.draw(
        figure,
        title="eq. 10.8",
        book_png=crop.raw,
        book_caption="o livro",
        parsed_latex=latex,
        symbols=[("q", "C", "charge")],
        answers=answers,
    )
    assert [button.label.get_text() for button in buttons] == ["Confere", "Não confere"]
    canvas.draw()
    at = (x * figure.bbox.width, y * figure.bbox.height)
    for name in ("button_press_event", "button_release_event"):
        canvas.callbacks.process(name, MouseEvent(name, canvas, *at, MouseButton.LEFT))
    return answers


def test_each_button_gives_its_answer() -> None:
    assert _click(r"q = C", 0.38, 0.1) == [True]
    assert _click(r"q = C", 0.62, 0.1) == [False]
    assert _click(r"q = C", 0.9, 0.9) == []


def test_the_screen_squeezes_only_the_wide_blank_gap() -> None:
    line = np.full((10, 100), 0.9)
    line[:, 0:5] = line[:, 95:100] = 0.1  # the equation and its number, 90 blank columns apart
    out = io.BytesIO()
    mpimg.imsave(out, line, cmap="gray", vmin=0, vmax=1, format="png")
    shown = compare.squeezed(out.getvalue())
    assert shown.shape[:2] == (10, 15)  # 5 + 5 ink columns kept, the gap cut to half the height
    assert shown[..., 0].min(axis=0)[[0, 4, 10, 14]].max() < 0.5


def test_an_equation_that_cannot_be_drawn_is_not_compared() -> None:
    with pytest.raises(view.ViewError):
        _click(r"\notacommand{", 0.38, 0.1)


def _pending(tmp_path: Path) -> Path:
    root, book = tmp_path / "corpus", tmp_path / "book.pdf"
    book.write_bytes(_book())
    ids = ["--root", str(root), "--id", "pdf:book"]
    assert cli.main(["add", *ids, "--pdf", str(book), "--number", "10.8"]) == cli.EXIT_OK
    cli._symbols_path(root, "pdf:book").write_text(SYMBOLS, encoding="utf-8")
    code = cli.main(["equation", *ids, "--label", "eq:rc", "--latex", LATEX, "--number", "10.8"])
    assert code == cli.EXIT_OK
    return root


def _approve(root: Path, monkeypatch: pytest.MonkeyPatch, answer: bool) -> tuple[int, dict]:
    seen: dict = {}

    def ask(**screen: object) -> bool:
        seen.update(screen)
        return answer

    monkeypatch.setattr(compare, "ask", ask)
    monkeypatch.setattr(cli, "_human_only_refusal", lambda: None)
    monkeypatch.setattr(cli, "_is_tty", lambda _stream: True)
    ids = ["--root", str(root), "--id", "pdf:book", "--label", "eq:rc", "--approver", "Owner"]
    return cli.main(["approve", *ids], stdin=_Tty()), seen


def test_not_confirmed_approves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _pending(tmp_path)
    code, seen = _approve(root, monkeypatch, False)
    assert code == cli.EXIT_ERROR
    assert seen["book_png"].startswith(b"\x89PNG") and "página 2" in seen["book_caption"]
    assert SourceStore(root).read_equations() == []


def test_confirmed_locks_the_equation_without_typing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _pending(tmp_path)
    key = tmp_path / "attest.key"
    key.write_bytes(b"k" * 64)
    monkeypatch.setenv("C5T_ATTEST_KEY", str(key))
    code, _seen = _approve(root, monkeypatch, True)
    assert code == cli.EXIT_OK
    (record,) = SourceStore(root).read_equations()
    assert record.page == 2 and record.crop_bbox is not None


def test_the_book_is_asked_for_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _pending(tmp_path)
    monkeypatch.setattr(books, "choose", lambda _id: pytest.fail("asked again"))
    again = ["add", "--root", str(tmp_path / "other"), "--id", "pdf:book", "--number", "10.8"]
    assert cli.main(again) == cli.EXIT_OK


def test_an_unknown_book_is_refused_without_a_terminal(tmp_path: Path, capsys) -> None:
    ids = ["--root", str(tmp_path / "c"), "--id", "pdf:other"]
    assert cli.main(["add", *ids, "--number", "10.8"]) == cli.EXIT_ERROR
    assert "no PDF is remembered" in capsys.readouterr().err
    assert cli.main(["add", *ids, "--number", "1", "--page", "1"]) == cli.EXIT_ERROR


def test_a_damaged_or_stale_book_list_only_asks_again(tmp_path: Path) -> None:
    books.remember("pdf:gone", tmp_path / "gone.pdf")
    assert books.recall("pdf:gone") is None
    (tmp_path / "data" / "books.json").write_text("[broken", encoding="utf-8")
    assert books.recall("pdf:gone") is None
