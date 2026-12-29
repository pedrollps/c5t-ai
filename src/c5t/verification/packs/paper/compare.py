"""The comparison screen: the book's equation beside ours, and two buttons.

Nothing is typed: the crop comes from :func:`c5t.verification.packs.paper.pdf.find_equation`,
the equation is
the parser's own form drawn by matplotlib, and the answer is a click on "Confere" or
"Não confere". The owner's eye on this screen is the proof; closing the window approves nothing.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

import numpy as np
from matplotlib import image as mpimg
from matplotlib.figure import Figure
from matplotlib.widgets import Button

from .view import _drawable, _escape

__all__ = ["BONE", "INK", "ask", "draw", "squeezed"]

#: c5t look: bone white on near black.
BONE = "#e9e4d8"
INK = "#0c0c0d"
_PANEL = "#1b1b1d"
_HOVER = "#33332f"


def squeezed(png: bytes) -> np.ndarray:
    """The crop as shown: blank gaps wider than half its height cut to that; nothing else changes.

    A printed equation and its number sit far apart on the line, so the whole line drawn in one
    panel is too small to read. Only the screen is squeezed; the stored crop keeps its bytes.
    """
    image = mpimg.imread(io.BytesIO(png), format="png")
    gray = image[..., :3].mean(axis=2) if image.ndim == 3 else image
    blank = gray.min(axis=0) > 200 / 255  # the same ink threshold as the equation finder
    keep, run, gap = np.ones(len(blank), dtype=bool), 0, max(1, len(gray) // 2)
    for column, empty in enumerate(blank):
        run = run + 1 if empty else 0
        keep[column] = run <= gap
    return image[:, keep]


def draw(
    figure: Figure,
    *,
    title: str,
    book_png: bytes,
    book_caption: str,
    parsed_latex: str,
    symbols: Sequence[tuple[str, str, str]],
    answers: list[bool],
) -> tuple[Button, Button]:
    """Lay the screen out on ``figure``; a click appends the answer to ``answers``.

    Raises:
        ViewError: The formula cannot be drawn, so there is nothing to compare.
    """
    drawn = _drawable(parsed_latex)
    figure.set_facecolor(INK)
    figure.suptitle(_escape(title), color=BONE, fontsize=13)
    book = figure.add_axes((0.02, 0.42, 0.62, 0.42))
    book.imshow(squeezed(book_png))
    book.set_axis_off()
    book.set_title(_escape(book_caption), color=BONE, fontsize=11)
    ours = figure.add_axes((0.66, 0.42, 0.32, 0.42))
    ours.set_axis_off()
    ours.set_title("a nossa equação", color=BONE, fontsize=11)
    size = 26 if len(parsed_latex) < 70 else 16
    ours.text(0.5, 0.5, drawn, color=BONE, fontsize=size, ha="center", va="center")
    lines = [f"{_escape(name)}  [{_escape(unit)}]  {_escape(text)}" for name, unit, text in symbols]
    figure.text(0.05, 0.36, "\n".join(lines), color=BONE, fontsize=10, va="top")

    def button(left: float, text: str, answer: bool) -> Button:
        axes = figure.add_axes((left, 0.05, 0.2, 0.1))
        made = Button(axes, text, color=_PANEL, hovercolor=_HOVER)
        made.label.set_color(BONE)
        made.label.set_fontsize(14)
        for spine in axes.spines.values():
            spine.set_color(BONE)
        made.on_clicked(lambda _event: answers.append(answer))
        return made

    return button(0.28, "Confere", True), button(0.52, "Não confere", False)


def ask(**screen: object) -> bool:  # pragma: no cover - needs a person at a display
    """Show the screen and wait; ``True`` only for a click on "Confere"."""
    from matplotlib import pyplot

    pyplot.switch_backend("TkAgg")
    answers: list[bool] = []
    figure = pyplot.figure("Conferência com o livro", figsize=(14, 6.5))
    buttons = draw(figure, answers=answers, **screen)  # type: ignore[arg-type]
    for button in buttons:
        button.on_clicked(lambda _event: pyplot.close(figure))
    pyplot.show(block=True)
    return answers == [True]
