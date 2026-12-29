"""Remember where each source's PDF is, so the owner gives the path once per machine."""

from __future__ import annotations

import hashlib
import os
import sys
import tomllib
from pathlib import Path


class PathsError(ValueError):
    """A source has no PDF path yet, or the saved file is broken."""


def paths_file() -> Path:
    """C5T_BOOK_PATHS, else the user's config folder (APPDATA on Windows, ~/.config else)."""
    if env := os.environ.get("C5T_BOOK_PATHS"):
        return Path(env)
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "c5t" / "book-paths.toml"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "c5t" / "book-paths.toml"


def load() -> dict[str, dict]:
    """source -> {"pdf": path, "sha256": first-seen sha256}."""
    path = paths_file()
    if not path.exists():
        return {}
    try:
        return tomllib.loads(path.read_text("utf-8")).get("source", {})
    except tomllib.TOMLDecodeError as exc:
        raise PathsError(f"{path} is broken: {exc}") from exc


def sha256_file(path: Path) -> str:
    """sha256 of a file's bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def remember(source: str, pdf: Path) -> dict:
    """Save source's PDF path and its sha256; the file must exist."""
    if not pdf.is_file():
        raise PathsError(f"{pdf} is not a file")
    known = load()
    known[source] = {"pdf": str(pdf.resolve()), "sha256": sha256_file(pdf)}
    path = paths_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# PDF paths for the c5t book check (one per source; written by c5t-book)", ""]
    for name in sorted(known):
        lines += [
            f"[source.{_key(name)}]",
            f"pdf = {_quote(known[name]['pdf'])}",
            f"sha256 = {_quote(known[name]['sha256'])}",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return known[source]


def pdf_for(source: str, ask=None) -> tuple[Path, str]:
    """(PDF path, note) for source; asks once through ask(prompt) when it is unknown."""
    entry = load().get(source)
    if entry is None:
        if ask is None:
            raise PathsError(f"no PDF path for {source}: run c5t-book set-pdf {source} <file>")
        entry = remember(source, Path(ask(f"PDF file for {source}: ").strip().strip('"')))
    pdf = Path(entry["pdf"])
    if not pdf.is_file():
        raise PathsError(f"{pdf} (for {source}) is gone: run c5t-book set-pdf again")
    note = "" if sha256_file(pdf) == entry["sha256"] else "PDF changed since its path was saved"
    return pdf, note


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _key(name: str) -> str:
    return name if name.replace("-", "").replace("_", "").isalnum() else _quote(name)
