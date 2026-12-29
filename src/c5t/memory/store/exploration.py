"""The exploration graph: for each intent, its tries, how each ended, and the dead ends they hit.

A query over the attempts table, the brake resets, the open handoffs and the dead-end items:
nothing new is stored. Lets a worker (or the owner) see what others already tried before trying.
"""

from __future__ import annotations

from pathlib import Path

from .attempts import Attempts
from .graph import Edge, Graph, Node
from .handoff import open_envelopes
from .store import MemoryStore


def _intents(attempts: Attempts) -> list[str]:
    rows = attempts.db.execute("SELECT DISTINCT intent_id FROM attempts ORDER BY intent_id")
    return [str(r[0]) for r in rows.fetchall()]


def _dead_ends_by_diff(store: MemoryStore) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for item in store.items():
        if item.kind == "dead_end" and item.diff:
            out.setdefault(item.diff.lower(), []).append(item.id)
    return out


def _intent_part(attempts: Attempts, intent: str, dead: dict[str, list[str]]) -> Graph:
    brake = "brake on" if attempts.brake_on(intent) else "open"
    part = Graph([Node(f"intent:{intent}", "intent", brake, intent, False)])
    prev = f"intent:{intent}"
    for try_ in attempts.history(intent):
        node_id = f"try:{try_['seq']}"
        label = f"{try_['outcome']} diff {try_['diff_sha256'][:12]}"
        part.nodes.append(Node(node_id, "try", try_["outcome"], label, False))
        part.edges.append(Edge(prev, node_id, "then"))
        for dead_id in dead.get(try_["diff_sha256"].lower(), []):
            part.edges.append(Edge(node_id, dead_id, "hit_dead_end"))
        prev = node_id
    return part


def exploration_graph(
    store: MemoryStore, attempts: Attempts, handoffs: Path | None = None
) -> Graph:
    dead = _dead_ends_by_diff(store)
    graph = Graph()
    used: set[str] = set()
    for intent in _intents(attempts):
        part = _intent_part(attempts, intent, dead)
        graph.nodes += part.nodes
        graph.edges += part.edges
        used.update(e.target for e in part.edges if e.kind == "hit_dead_end")
        for env in open_envelopes(handoffs, intent) if handoffs else []:
            graph.nodes.append(
                Node(f"handoff:{env.id}", env.kind.lower(), "open", env.text[:80], False)
            )
            graph.edges.append(Edge(f"intent:{intent}", f"handoff:{env.id}", "handoff"))
    for dead_id in sorted(used):
        item = store.get(dead_id)
        if item is not None:
            graph.nodes.append(Node(item.id, item.kind, item.status.value, item.text[:80], False))
    return graph
