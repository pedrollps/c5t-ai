"""The shared objects graph: parts, signals, equations, sources and the items that cite them.

A query over the items that already exist, not a second store and not extracted by an LLM.
An edge comes from something written down: an id in `extra["refs"]`, another item's id in the
text, `superseded_by`, or a file two items both depend on. Same items, same graph, same order.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field

from .items import MemoryItem
from .store import MemoryStore

OBJECT_KINDS = ("part", "signal", "equation", "source")
ID_IN_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*[0-9A-Za-z]")
EDGE_KINDS = ("refs", "mentions", "superseded_by", "shares_file")


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    status: str
    label: str  # first 80 characters of the text
    is_object: bool


@dataclass(frozen=True, order=True)
class Edge:
    source: str
    target: str
    kind: str
    via: str = ""  # the file, for shares_file


@dataclass
class Graph:
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)

    def node(self, node_id: str) -> Node | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def neighbors(self, node_id: str, depth: int = 1) -> Graph:
        """The part of the graph within `depth` steps of one node (edges both ways)."""
        seen = _reach(self._adjacency(), node_id, depth)
        return Graph(
            [n for n in self.nodes if n.id in seen],
            [e for e in self.edges if e.source in seen and e.target in seen],
        )

    def _adjacency(self) -> dict[str, set[str]]:
        near: dict[str, set[str]] = {}
        for edge in self.edges:
            near.setdefault(edge.source, set()).add(edge.target)
            near.setdefault(edge.target, set()).add(edge.source)
        return near


def _reach(near: dict[str, set[str]], start: str, depth: int) -> set[str]:
    seen, queue = {start}, deque([(start, 0)])
    while queue:
        current, dist = queue.popleft()
        if dist == depth:
            continue
        for nxt in sorted(near.get(current, set()) - seen):
            seen.add(nxt)
            queue.append((nxt, dist + 1))
    return seen


def _node(item: MemoryItem) -> Node:
    label = " ".join(item.text.split())[:80]
    return Node(item.id, item.kind, item.status.value, label, item.kind in OBJECT_KINDS)


def _item_edges(item: MemoryItem, ids: set[str]) -> set[Edge]:
    refs = item.extra.get("refs")
    named = {r for r in (refs if isinstance(refs, list) else []) if isinstance(r, str)}
    out = {Edge(item.id, ref, "refs") for ref in named & ids if ref != item.id}
    mentioned = set(ID_IN_TEXT.findall(item.text)) & ids
    out |= {Edge(item.id, word, "mentions") for word in mentioned if word != item.id}
    if item.superseded_by in ids:
        out.add(Edge(item.id, str(item.superseded_by), "superseded_by"))
    return out


def _file_edges(items: list[MemoryItem]) -> set[Edge]:
    by_file: dict[str, list[str]] = {}
    for item in items:
        for path in item.files:
            by_file.setdefault(path.replace("\\", "/").lower(), []).append(item.id)
    out: set[Edge] = set()
    for path, owners in by_file.items():
        owners = sorted(set(owners))
        for i, first in enumerate(owners):
            out.update(Edge(first, other, "shares_file", path) for other in owners[i + 1 :])
    return out


def objects_graph(store: MemoryStore, include_dead: bool = True) -> Graph:
    """Every item as a node; `include_dead=False` leaves out superseded and stale items."""
    items = [it for it in store.items() if include_dead or it.live]
    ids = {it.id for it in items}
    edges: set[Edge] = _file_edges(items)
    for item in items:
        edges |= _item_edges(item, ids)
    return Graph(sorted((_node(it) for it in items), key=lambda n: n.id), sorted(edges))
