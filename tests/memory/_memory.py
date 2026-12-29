"""Items and paths shared by the memory tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from c5t.memory.lookup.config import MemoryConfig
from c5t.memory.lookup.glossary import Glossary
from c5t.memory.lookup.items import ItemStatus, MemoryItem
from c5t.memory.lookup.store import MemoryStore

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT / "workflow"


def item(item_id: str, text: str, **kw: Any) -> MemoryItem:
    if kw.get("status", ItemStatus.VERIFIED) is ItemStatus.VERIFIED:
        kw.setdefault("source", "decision")
    kw.setdefault("status", ItemStatus.VERIFIED)
    kw.setdefault("kind", "decision")
    kw.setdefault("scope", "ratio_control")
    return MemoryItem(id=item_id, text=text, **kw)


SMALL = [
    item("ADR-0101", "Use a PI controller for the CVT ratio loop; derivative action was dropped."),
    item("ADR-0102", "Maximum percent overshoot of the ratio step response is 8 percent."),
    item("EQ-01", "CVT ratio i = r_secondary / r_primary.", kind="equation"),
    item(
        "DEAD-00",
        "Dead end: raising Kp above 2.5 made the ratio oscillate.",
        kind="dead_end",
        source="judge",
        error_fp="aaaa1111",
        diff="bbbb2222cccc",
        files=("src/ratio.c",),
    ),
    item(
        "RUN-1",
        "Run 1: logged belt and clutch; reading 42.0; no decision taken.",
        kind="run_log",
        status=ItemStatus.UNVERIFIED,
        source="run_log",
        scope="thermal",
    ),
]

GROUPS = [
    ["overshoot", "peak overshoot", "percent overshoot"],
    ["d term", "derivative"],
    ["ratio loop", "ratio controller"],
]


@pytest.fixture
def config() -> MemoryConfig:
    return MemoryConfig(glossary=Glossary(GROUPS))


@pytest.fixture
def store(config: MemoryConfig):
    with MemoryStore(config) as s:
        s.add_many(SMALL)
        yield s
