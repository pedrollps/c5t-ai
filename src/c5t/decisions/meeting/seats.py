"""Who sits at the meeting table.

The owner is the chair. Two or more model seats propose, challenge and mark the options ready.
A helper seat (a cloud model through the owner's MCP bridge) is read only: it may post notes, which
show in the meeting log with its label, "Helper [MODEL]", but never count for consensus.
The system seat closes a meeting at the round cap.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .errors import DecisionsError


class Role(StrEnum):
    CHAIR = "chair"
    MODEL = "model"
    HELPER = "helper"
    SYSTEM = "system"


SYSTEM_SEAT = "system"


@dataclass(frozen=True)
class Seat:
    name: str
    role: Role
    model: str = ""

    def __post_init__(self) -> None:
        if not self.name or any(c.isspace() for c in self.name):
            raise DecisionsError(f"bad seat name {self.name!r}")
        if self.role in (Role.MODEL, Role.HELPER) and not self.model:
            raise DecisionsError(f"seat {self.name}: a {self.role.value} seat needs its model")

    @property
    def label(self) -> str:
        """How the seat shows in the log: ``name [model]`` for model and helper seats."""
        return f"{self.name} [{self.model}]" if self.model else self.name

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "role": self.role.value, "model": self.model}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Seat:
        try:
            role = Role(data.get("role", ""))
        except ValueError as exc:
            raise DecisionsError(f"seat {data.get('name')!r}: unknown role") from exc
        return cls(name=str(data.get("name", "")), role=role, model=str(data.get("model", "")))


def check_table(seats: tuple[Seat, ...]) -> None:
    """The plan's table: exactly one chair (the owner), two or more model seats, unique names."""
    names = [seat.name for seat in seats]
    if len(set(names)) != len(names):
        raise DecisionsError("seat names must be unique")
    if SYSTEM_SEAT in names:
        raise DecisionsError(f"seat name {SYSTEM_SEAT!r} is reserved")
    roles = [seat.role for seat in seats]
    if roles.count(Role.CHAIR) != 1:
        raise DecisionsError("the table needs exactly one chair (the owner)")
    if roles.count(Role.MODEL) < 2:
        raise DecisionsError("the table needs two or more model seats")
    if Role.SYSTEM in roles:
        raise DecisionsError("the system seat is added by the meeting, not listed")
