"""Read book.toml: the equations to find, each with its source, number and the c5t equation."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


class WantsError(ValueError):
    """book.toml is unreadable or an equation lacks a required field."""


@dataclass(frozen=True)
class Wanted:
    """One equation to find in a source PDF."""

    item_id: str
    claim_id: str
    source: str
    label: str
    latex: str
    hint: tuple[str, ...] = field(default_factory=tuple)
    page: int | None = None
    extra_lines: int = 0


def load(path: Path) -> list[Wanted]:
    """Every [[equation]] of book.toml, in file order; ids must be unique."""
    try:
        raw = tomllib.loads(path.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise WantsError(f"cannot read {path}: {exc}") from exc
    out: list[Wanted] = []
    for n, item in enumerate(raw.get("equation", []), start=1):
        try:
            out.append(
                Wanted(
                    item_id=str(item["id"]),
                    claim_id=str(item.get("claim_id", "")),
                    source=str(item["source"]),
                    label=str(item["label"]),
                    latex=str(item.get("latex", "")),
                    hint=tuple(item.get("hint", [])),
                    page=int(item["page"]) if "page" in item else None,
                    extra_lines=int(item.get("extra_lines", 0)),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise WantsError(f"equation {n}: missing or wrong {exc}") from exc
    ids = [w.item_id for w in out]
    if len(set(ids)) != len(ids):
        raise WantsError("equation ids must be unique")
    return out
