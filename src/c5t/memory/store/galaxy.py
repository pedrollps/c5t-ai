"""Memory as a galaxy: items grouped in shelves, found in two steps, and only step 2 counts.

The owner's picture (2026-12-25): a library or a galaxy, organized in clusters, everything
indexed; first "I think it's here", then deterministic.

1. Hint ("I think it's here"): the question's vector picks the nearest shelves (clusters of
   items' vectors) and the nearest items on them. A hint points somewhere and proves nothing.
2. Confirm (deterministic): a hint counts only if the item is live, its text still has the
   hash it was indexed with, and it holds enough of the question's words (the same coverage
   rule as lookup). The exact lookup's own hits are confirmed the same way.

Only confirmed items can back a claim. Vectors live in the memory's own SQLite file; when the
sqlite-vec extension is installed, SQLite ranks them itself; clusters come from scikit-learn
when it is installed, otherwise from a small k-means here (same seed, same shelves).
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from typing import Any

from .embedders import Embedder
from .items import ItemStatus
from .lookup import coverage, lookup
from .store import MemoryStore

_DDL = """
CREATE TABLE IF NOT EXISTS galaxy_items (id TEXT PRIMARY KEY, sha TEXT NOT NULL,
    shelf INTEGER NOT NULL, vec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS galaxy_shelves (shelf INTEGER PRIMARY KEY, centroid TEXT NOT NULL,
    size INTEGER NOT NULL);
"""
_CLEAR = "DELETE FROM galaxy_items; DELETE FROM galaxy_shelves;"
LIVE = (ItemStatus.VERIFIED, ItemStatus.UNVERIFIED)


def _with_vec(db: Any) -> bool:
    """Load sqlite-vec into this connection when it is installed (True), else rank in Python."""
    try:
        import sqlite_vec
    except ImportError:
        return False
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    return True


def text_sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _kmeans(vectors: list[list[float]], k: int, rounds: int = 25) -> list[int]:
    """Plain k-means with a fixed seed: the fallback when scikit-learn isn't installed."""
    rng = random.Random(0)  # noqa: S311 (shelves, not security)
    centres = [list(v) for v in rng.sample(vectors, k)]
    labels = [0] * len(vectors)
    for _ in range(rounds):
        labels = [max(range(k), key=lambda c, v=v: cosine(v, centres[c])) for v in vectors]
        for c in range(k):
            members = [v for v, lab in zip(vectors, labels, strict=True) if lab == c]
            if members:
                centres[c] = [sum(col) / len(members) for col in zip(*members, strict=True)]
    return labels


def shelves_for(vectors: list[list[float]], k: int) -> list[int]:
    k = max(1, min(k, len(vectors)))
    try:
        from sklearn.cluster import KMeans
    except ImportError:
        return _kmeans(vectors, k)
    return [int(x) for x in KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(vectors)]


@dataclass(frozen=True)
class Galaxy:
    store: MemoryStore
    embedder: Embedder
    shelves: int = 8
    hint_k: int = 10

    def build(self) -> dict[str, Any]:
        """(Re)index every live item: its vector, its shelf, and each shelf's centre."""
        self.store.db.executescript(_DDL)
        self.store.db.executescript(_CLEAR)
        # by id, so the shelves don't depend on the order the notes were added in
        live = sorted((i for i in self.store.items() if i.status in LIVE), key=lambda i: i.id)
        if not live:
            return {"items": 0, "shelves": 0, "embedder": self.embedder.name}
        vectors = self.embedder.embed([i.text for i in live])
        labels = shelves_for(vectors, self.shelves)
        rows = [
            (i.id, text_sha(i.text), lab, json.dumps(v))
            for i, lab, v in zip(live, labels, vectors, strict=True)
        ]
        self.store.db.executemany("INSERT INTO galaxy_items VALUES (?, ?, ?, ?)", rows)
        for shelf in sorted(set(labels)):
            members = [v for v, lab in zip(vectors, labels, strict=True) if lab == shelf]
            centre = [sum(col) / len(members) for col in zip(*members, strict=True)]
            self.store.db.execute(
                "INSERT INTO galaxy_shelves VALUES (?, ?, ?)",
                (shelf, json.dumps(centre), len(members)),
            )
        self.store.db.commit()
        return {"items": len(live), "shelves": len(set(labels)), "embedder": self.embedder.name}

    def hints(self, question: str) -> list[dict[str, Any]]:
        """Step 1: the nearest items on the two nearest shelves. Pointers, not evidence."""
        self.store.db.executescript(_DDL)
        qv = self.embedder.embed([question])[0]
        centres = self.store.db.execute("SELECT shelf, centroid FROM galaxy_shelves").fetchall()
        near = [r[0] for r in sorted(centres, key=lambda r: -cosine(qv, json.loads(r[1])))[:2]]
        rows = [
            r
            for r in self.store.db.execute(
                "SELECT id, sha, shelf, vec FROM galaxy_items"
            ).fetchall()
            if r[2] in near
        ]
        if _with_vec(self.store.db):  # SQLite ranks: cosine distance, 0 = same direction
            query = json.dumps(qv)
            scored = [
                (
                    1
                    - self.store.db.execute(
                        "SELECT vec_distance_cosine(?, ?)", (v, query)
                    ).fetchone()[0],
                    i,
                    s,
                    sh,
                )
                for i, s, sh, v in rows
            ]
        else:
            scored = [(cosine(qv, json.loads(v)), i, s, sh) for i, s, sh, v in rows]
        best = sorted(scored, reverse=True)[: self.hint_k]
        return [
            {"id": i, "sha": s, "shelf": sh, "near": round(score, 4)} for score, i, s, sh in best
        ]

    def shelf_of(self, ids: list[str]) -> dict[str, int]:
        """Which shelf each note is on (notes added since the last build have none)."""
        self.store.db.executescript(_DDL)
        marks = ",".join("?" * len(ids))
        rows = self.store.db.execute(
            f"SELECT id, shelf FROM galaxy_items WHERE id IN ({marks})",  # noqa: S608 (only ?s)
            ids,
        ).fetchall()
        return dict(rows)

    def find(self, question: str) -> dict[str, Any]:
        """Both steps: hints, then only what the exact index confirms."""
        hints = self.hints(question)
        exact = [h.id for h in lookup(self.store, question).hits]
        confirmed, seen = [], set()
        for item_id, sha in [(i, None) for i in exact] + [(h["id"], h["sha"]) for h in hints]:
            if item_id in seen:
                continue
            seen.add(item_id)
            row = self._confirm(question, item_id, sha)
            if row:
                confirmed.append(row)
        return {
            "question": question,
            "hints": hints,
            "confirmed": confirmed,
            "evidence": "confirmed items only; hints prove nothing",
        }

    def _confirm(self, question: str, item_id: str, sha: str | None) -> dict[str, Any] | None:
        item = self.store.get(item_id)
        if item is None or item.status not in LIVE:
            return None
        if sha is not None and sha != text_sha(item.text):
            return None  # changed since it was indexed: rebuild the galaxy
        share = coverage(
            self.store.canon(question), self.store.canon(item.text), self.store.config.coverage_stem
        )
        if share == 0 or share < self.store.config.not_found_cutoff:
            return None
        return {
            "id": item.id,
            "status": item.status.value,
            "coverage": share,
            "sha": text_sha(item.text),
            "text": item.text,
        }
