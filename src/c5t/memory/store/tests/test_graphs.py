"""Tests for the objects graph, the exploration graph and the Obsidian export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.memory.store import handoff
from c5t.memory.store.attempts import Attempts
from c5t.memory.store.exploration import exploration_graph
from c5t.memory.store.graph import objects_graph
from c5t.memory.store.graph_cli import run
from c5t.memory.store.items import ItemStatus
from c5t.memory.store.obsidian import MARKER, ExportError, export
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import item

D1, D2 = "1" * 64, "2" * 64


def _store() -> MemoryStore:
    store = MemoryStore()
    store.add(
        item("PART-belt", "Belt of the eCVT, see SIG-ratio.", kind="part", files=("cad/belt",))
    )
    store.add(
        item(
            "SIG-ratio",
            "Measured ratio signal.",
            kind="signal",
            extra={"refs": ["EQ-01", "missing-id"]},
        )
    )
    store.add(item("EQ-01", "i = r_s / r_p", kind="equation", files=("cad/belt",)))
    store.add(item("SRC-book", "Textbook, chapter 3.", kind="source"))
    store.add(
        item(
            "DEAD-1",
            "Kp 3 oscillates",
            kind="dead_end",
            source="judge",
            error_fp="aaaa1111",
            diff=D1,
        )
    )
    store.supersede("SRC-book", item("SRC-book2", "Textbook, 2nd edition.", kind="source"))
    return store


def test_objects_graph_edges_come_from_what_is_written() -> None:
    graph = objects_graph(_store())
    kinds = {(e.source, e.target, e.kind) for e in graph.edges}
    assert ("PART-belt", "SIG-ratio", "mentions") in kinds
    assert ("SIG-ratio", "EQ-01", "refs") in kinds
    assert ("SRC-book", "SRC-book2", "superseded_by") in kinds
    assert ("EQ-01", "PART-belt", "shares_file") in kinds
    assert not any(e.target == "missing-id" for e in graph.edges)
    assert graph.node("PART-belt").is_object and not graph.node("DEAD-1").is_object
    assert objects_graph(_store()) == graph  # same items, same graph


def test_live_only_and_neighbors() -> None:
    store = _store()
    assert objects_graph(store, include_dead=False).node("SRC-book") is None
    around = objects_graph(store).neighbors("SIG-ratio", 1)
    assert {n.id for n in around.nodes} == {"SIG-ratio", "PART-belt", "EQ-01"}
    assert {n.id for n in objects_graph(store).neighbors("SIG-ratio", 0).nodes} == {"SIG-ratio"}


def test_exploration_graph(tmp_path: Path) -> None:
    store = _store()
    attempts = Attempts(store)
    attempts.record("I-1", D2, "fail", "bbbb2222")
    attempts.record("I-1", D1, "fail", "aaaa1111")
    attempts.record("I-2", D2, "pass")
    folder = tmp_path / "handoffs"
    handoff.write(folder, handoff.Envelope("WISHLIST", "I-1", "pi", "need data", "k", wish="map"))
    graph = exploration_graph(store, attempts, folder)
    ids = [n.id for n in graph.nodes]
    assert "intent:I-1" in ids and "intent:I-2" in ids and "DEAD-1" in ids
    then = [(e.source, e.target) for e in graph.edges if e.kind == "then"]
    assert then[:2] == [("intent:I-1", "try:1"), ("try:1", "try:2")]
    assert ("try:2", "DEAD-1", "hit_dead_end") in {
        (e.source, e.target, e.kind) for e in graph.edges
    }
    assert any(e.kind == "handoff" for e in graph.edges)


def test_obsidian_export_writes_notes_and_keeps_others_safe(tmp_path: Path) -> None:
    store = _store()
    store.add(
        item(
            "NOTE-1",
            "token ghp_" + "a" * 36,
            kind="note",
            status=ItemStatus.UNVERIFIED,
            source="note",
        )
    )
    attempts = Attempts(store)
    attempts.record("I-1", D1, "fail", "aaaa1111")
    out = tmp_path / "vault"
    report = export(store, attempts, out)
    assert "index.md" in report.written and "intents/I-1.md" in report.written
    belt = (out / "items" / "PART-belt.md").read_text("utf-8")
    assert "status: verified" in belt and "[[SIG-ratio]]" in belt and "`cad/belt`" in belt
    assert "[[DEAD-1]]" in (out / "intents" / "I-1.md").read_text("utf-8")
    assert "ghp_" not in (out / "items" / "NOTE-1.md").read_text("utf-8")
    again = export(store, attempts, out)
    assert again.removed == [] and json.loads((out / MARKER).read_text("utf-8")) == sorted(
        again.written
    )
    (out / "mine.md").write_text("The owner's own note")
    with pytest.raises(ExportError, match="didn't write"):
        export(store, attempts, out)
    other = tmp_path / "notes"
    other.mkdir()
    (other / "x.md").write_text("x")
    with pytest.raises(ExportError, match="empty folder"):
        export(store, attempts, other)


def test_export_removes_only_its_own_old_files(tmp_path: Path) -> None:
    store = _store()
    attempts = Attempts(store)
    out = tmp_path / "vault"
    export(store, attempts, out)
    marker = json.loads((out / MARKER).read_text("utf-8"))
    marker.append("items/OLD.md")
    (out / "items" / "OLD.md").write_text("old")
    (out / MARKER).write_text(json.dumps(marker))
    assert export(store, attempts, out).removed == ["items/OLD.md"]


def test_cli(tmp_path: Path) -> None:
    cfg = tmp_path / "memory.toml"
    cfg.write_text('[memory]\ndb = "m.db"\n')
    items = tmp_path / "items.json"
    items.write_text(
        json.dumps(
            [
                {
                    "id": "EQ-1",
                    "kind": "equation",
                    "text": "x = y",
                    "status": "verified",
                    "source": "decision",
                }
            ]
        )
    )
    from c5t.memory.store.cli import run as memory_run

    assert memory_run(["--config", str(cfg), "add", "--items", str(items)])[1] == 0
    out, code = run(["--config", str(cfg), "objects", "--around", "EQ-1"])
    assert code == 0 and out["nodes"][0]["id"] == "EQ-1"
    assert run(["--config", str(cfg), "objects", "--around", "nope"])[1] == 2
    assert run(["--config", str(cfg), "exploration"])[0] == {"nodes": [], "edges": []}
    out, code = run(["--config", str(cfg), "obsidian", "--out", str(tmp_path / "v")])
    assert code == 0 and "items/EQ-1.md" in out["written"]
    assert run(["--config", str(cfg), "plan"])[0]["done"] is True
    state = str(tmp_path / "planner.json")
    assert run(["--config", str(cfg), "plan", "--state", state])[0]["done"] is True
    assert run(["--config", str(cfg), "plan", "--state", state])[0] == {
        "changed": False,
        "steps": [],
    }
