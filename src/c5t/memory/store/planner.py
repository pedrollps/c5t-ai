"""Planner that wakes on change: when memory changed it lists where work is missing, else sleeps.

Old c5t plan, ARTEX idea 3: every write wakes the planner; it only sends work where there is
a gap; when it sends nothing, the task is done. The gaps are read from the objects graph and the
items, with fixed rules and no model:
- an object (part, signal, equation, source) that no VERIFIED item cites: "check" it;
- a STALE item: "recheck" it (c5t-memory recheck runs its receipt's command again);
- an UNVERIFIED item that cites objects: "verify" it, after the objects it cites are checked.
A step lists what it needs; it is ready when every need is VERIFIED. The planner never runs work
itself: it hands the list to whoever dispatches (the harness or the owner).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .graph import Graph, objects_graph
from .items import ItemStatus, MemoryItem
from .store import MemoryStore


@dataclass(frozen=True)
class Step:
    action: str  # check | recheck | verify
    target: str
    reason: str
    needs: tuple[str, ...] = ()


@dataclass
class Plan:
    fingerprint: str
    steps: list[Step] = field(default_factory=list)
    ready: list[str] = field(default_factory=list)  # targets whose needs are all met

    @property
    def done(self) -> bool:
        return not self.steps

    def to_dict(self) -> dict:
        return {"fingerprint": self.fingerprint, "done": self.done, "ready": self.ready,
                "steps": [asdict(s) for s in self.steps]}  # fmt: skip


def fingerprint(store: MemoryStore) -> str:
    """Same items with the same status and text = same fingerprint; any write changes it."""
    rows = sorted((it.id, it.status.value, it.text, it.superseded_by or "") for it in store.items())
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def plan(store: MemoryStore) -> Plan:
    items = list(store.items())
    graph = objects_graph(store, include_dead=False)
    verified = {it.id for it in items if it.status is ItemStatus.VERIFIED}
    steps = _checks(graph, verified) + _rechecks(items) + _verifies(graph, verified)
    ready = [s.target for s in steps if all(n in verified for n in s.needs)]
    return Plan(fingerprint(store), steps, ready)


def _checks(graph: Graph, verified: set[str]) -> list[Step]:
    """Objects that no verified item is or cites."""
    backed = verified | {e.target for e in graph.edges if e.source in verified}
    return [
        Step("check", n.id, f"no verified item backs this {n.kind}")
        for n in graph.nodes
        if n.is_object and n.id not in backed
    ]


def _rechecks(items: list[MemoryItem]) -> list[Step]:
    stale = sorted(it.id for it in items if it.status is ItemStatus.STALE)
    return [Step("recheck", i, "a file it depends on changed") for i in stale]


def _verifies(graph: Graph, verified: set[str]) -> list[Step]:
    """Unverified claims that cite objects; they wait for the objects they cite."""
    objects = {n.id for n in graph.nodes if n.is_object}
    claims = [n.id for n in graph.nodes if not n.is_object and n.status == "unverified"]
    out = []
    for claim in claims:
        cites = _cites(graph, claim, objects)
        if cites:
            needs = tuple(c for c in cites if c not in verified)
            out.append(Step("verify", claim, "claim citing objects, no receipt yet", needs))
    return out


def _cites(graph: Graph, source: str, objects: set[str]) -> list[str]:
    return sorted({e.target for e in graph.edges if e.source == source} & objects)


def wake(store: MemoryStore, state: Path) -> Plan | None:
    """The plan when memory changed since the last wake (state file keeps the fingerprint)."""
    now = fingerprint(store)
    last = json.loads(state.read_text("utf-8")) if state.is_file() else {}
    if last.get("fingerprint") == now:
        return None
    result = plan(store)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8", newline="\n")
    return result
