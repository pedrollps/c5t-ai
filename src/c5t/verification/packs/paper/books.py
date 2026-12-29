"""Each book is asked for once: source id -> path of its PDF, in the user's data folder."""

from __future__ import annotations

import json
from pathlib import Path

from .receipts import data_dir
from .sources import write_atomic

__all__ = ["choose", "recall", "remember"]


def _index() -> Path:
    return data_dir() / "books.json"


def _read() -> dict[str, str]:
    try:
        data = json.loads(_index().read_text(encoding="utf-8"))
    except (OSError, ValueError):  # no list yet, or a damaged one: the book is asked for again
        return {}
    return data if isinstance(data, dict) else {}


def recall(source_id: str) -> Path | None:
    """The remembered PDF, if it is still there."""
    path = _read().get(source_id)
    return Path(path) if isinstance(path, str) and Path(path).is_file() else None


def remember(source_id: str, pdf_file: Path) -> None:
    books = _read() | {source_id: str(pdf_file.resolve())}
    text = json.dumps(books, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    write_atomic(_index(), text.encode("utf-8"))


def choose(source_id: str) -> Path | None:  # pragma: no cover - needs a person at a display
    """Ask for the PDF with the system's file dialog; ``None`` when it is cancelled."""
    from tkinter import Tk, filedialog

    window = Tk()
    window.withdraw()
    try:
        name = filedialog.askopenfilename(
            title=f"PDF de {source_id}", filetypes=[("PDF", "*.pdf")], parent=window
        )
    finally:
        window.destroy()
    return Path(name) if name else None
