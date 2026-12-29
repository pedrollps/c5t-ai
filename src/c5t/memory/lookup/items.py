"""The memory item: one decision, parameter, equation, dead end, note or run log."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class ItemStatus(StrEnum):
    """Seal of an item. Only VERIFIED items get exact keys (L2) other than their id."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    SUPERSEDED = "superseded"
    STALE = "stale"


LIVE = (ItemStatus.VERIFIED, ItemStatus.UNVERIFIED)
VERIFYING_SOURCES = ("judge", "decision")
L1_PRIORITY = {"dead_end": 0, "decision": 1, "param": 2, "equation": 3}


class ItemError(ValueError):
    """An item is malformed or breaks a write rule."""


@dataclass(frozen=True)
class MemoryItem:
    """What memory stores. ``source`` says who wrote it; VERIFIED needs judge or decision.

    ``files`` are paths the item depends on: when one changes in Git the item goes STALE.
    ``error_fp`` and ``diff`` together are the exact key of a dead end.
    """

    id: str
    kind: str
    text: str
    scope: str = ""
    status: ItemStatus = ItemStatus.UNVERIFIED
    source: str = "note"
    commit: str | None = None
    files: tuple[str, ...] = ()
    error_fp: str | None = None
    diff: str | None = None
    superseded_by: str | None = None
    extra: dict[str, Any] = field(default_factory=dict[str, Any])

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip() or any(c.isspace() for c in self.id):
            raise ItemError(f"bad item id {self.id!r}")
        if not self.text.strip():
            raise ItemError(f"item {self.id}: empty text")
        if self.status is ItemStatus.VERIFIED and self.source not in VERIFYING_SOURCES:
            raise ItemError(
                f"item {self.id}: VERIFIED needs source in {VERIFYING_SOURCES}, got {self.source!r}"
            )
        if bool(self.error_fp) != bool(self.diff):
            raise ItemError(f"item {self.id}: error_fp and diff go together")

    @property
    def live(self) -> bool:
        return self.status in LIVE

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["files"] = list(self.files)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MemoryItem:
        known = {
            "id",
            "kind",
            "text",
            "scope",
            "status",
            "source",
            "commit",
            "files",
            "error_fp",
            "diff",
            "superseded_by",
            "extra",
        }
        unknown = {k: v for k, v in data.items() if k not in known}
        try:
            status = ItemStatus(data.get("status", "unverified"))
        except ValueError as exc:
            raise ItemError(f"item {data.get('id')!r}: unknown status") from exc
        return cls(
            id=str(data.get("id", "")),
            kind=str(data.get("kind", "note")),
            text=str(data.get("text", "")),
            scope=str(data.get("scope", "")),
            status=status,
            source=str(data.get("source", "note")),
            commit=data.get("commit"),
            files=tuple(data.get("files", ())),
            error_fp=data.get("error_fp"),
            diff=data.get("diff"),
            superseded_by=data.get("superseded_by"),
            extra={**data.get("extra", {}), **unknown},
        )
