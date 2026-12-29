"""Writes the memory as a folder of Markdown notes with [[links]], to look at in Obsidian.

Only a viewer: one note per item (with its seal, source and links from the objects graph), one
per intent (its tries and the dead ends they hit), and an index. Text is scrubbed of secrets.
It writes only into an empty folder or one it wrote before (a `.c5t-export` list of its own
files), and on a new export it removes only files from that list: the owner's own notes are safe.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .attempts import Attempts
from .exploration import exploration_graph
from .graph import Graph, objects_graph
from .items import MemoryItem
from .scrubber import scrub
from .store import MemoryStore

MARKER = ".c5t-export"
UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


class ExportError(RuntimeError):
    """The folder holds files this export didn't write."""


@dataclass
class ExportReport:
    folder: str
    written: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def note_name(node_id: str) -> str:
    return UNSAFE.sub("_", node_id)


def _owned(folder: Path) -> set[str]:
    marker = folder / MARKER
    present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    present.discard(MARKER)
    if not marker.is_file():
        if present:
            raise ExportError(f"{folder} has files c5t didn't write; pick an empty folder")
        return set()
    owned = set(json.loads(marker.read_text("utf-8")))
    foreign = sorted(present - owned)
    if foreign:
        raise ExportError(f"{folder} has files c5t didn't write: {foreign[:3]}")
    return owned


def _item_note(item: MemoryItem, graph: Graph) -> str:
    links = sorted(
        {
            (e.kind, e.target if e.source == item.id else e.source)
            for e in graph.edges
            if item.id in (e.source, e.target)
        }
    )
    lines = [
        "---",
        f"id: {item.id}",
        f"kind: {item.kind}",
        f"status: {item.status.value}",
        f"source: {item.source}",
        f"scope: {item.scope or '-'}",
        f"commit: {item.commit or '-'}",
        "---",
        "",
        scrub(item.text, None).text,
    ]
    if links:
        lines += ["", "## Links", *(f"- {kind}: [[{note_name(other)}]]" for kind, other in links)]
    if item.files:
        lines += ["", "## Files", *(f"- `{f}`" for f in item.files)]
    return "\n".join(lines) + "\n"


def _chain(explore: Graph, start: str) -> list[str]:
    """The intent's tries in order, following its `then` edges."""
    nexts = {e.source: e.target for e in explore.edges if e.kind == "then"}
    out, current = [], start
    while current in nexts:
        current = nexts[current]
        out.append(current)
    return out


def _try_line(explore: Graph, try_id: str) -> str:
    node = explore.node(try_id)
    dead = [e.target for e in explore.edges if e.source == try_id and e.kind == "hit_dead_end"]
    hits = "".join(f" -> [[{note_name(d)}]]" for d in dead)
    return f"- {try_id}: {node.label if node else ''}{hits}"


def _intent_notes(explore: Graph) -> dict[str, str]:
    notes: dict[str, str] = {}
    for node in (n for n in explore.nodes if n.kind == "intent"):
        lines = [f"# {node.label}", "", f"State: {node.status}", "", "## Tries"]
        lines += [_try_line(explore, t) for t in _chain(explore, node.id)]
        notes[f"intents/{note_name(node.label)}.md"] = "\n".join(lines) + "\n"
    return notes


def _index(graph: Graph, intents: list[str]) -> str:
    lines = ["# c5t memory", ""]
    for kind in sorted({n.kind for n in graph.nodes}):
        lines += [
            f"## {kind}",
            *(f"- [[{note_name(n.id)}]] {n.label}" for n in graph.nodes if n.kind == kind),
            "",
        ]
    if intents:
        lines += ["## intents", *(f"- [[{Path(p).stem}]]" for p in intents)]
    return "\n".join(lines).rstrip("\n") + "\n"


def export(store: MemoryStore, attempts: Attempts, folder: Path) -> ExportReport:
    folder.mkdir(parents=True, exist_ok=True)
    owned = _owned(folder)
    graph = objects_graph(store)
    files = {f"items/{note_name(it.id)}.md": _item_note(it, graph) for it in store.items()}
    intents = _intent_notes(exploration_graph(store, attempts))
    files.update(intents)
    files["index.md"] = _index(graph, sorted(intents))
    report = ExportReport(str(folder))
    for rel in sorted(owned - set(files)):
        (folder / rel).unlink(missing_ok=True)
        report.removed.append(rel)
    for rel, text in sorted(files.items()):
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        report.written.append(rel)
    (folder / MARKER).write_text(
        json.dumps(sorted(files), indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    return report
