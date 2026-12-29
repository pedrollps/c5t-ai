"""The SQLite store: items, exact keys (L2) and the FTS5 index (L3).

Write rules (from the plan): nothing is deleted or overwritten. A newer item supersedes an
older one and points back through ``superseded_by``; an item whose files changed goes STALE.
Superseded and stale items leave the index and the exact keys, but stay readable by id.
Only VERIFIED items (source judge or decision) get dead-end keys, and only judge or
decision may promote a question to an exact key.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from typing import Any

from c5t.core.hashing import sha256_text

from .config import MemoryConfig
from .items import VERIFYING_SOURCES, ItemError, ItemStatus, MemoryItem
from .receipts import ReceiptLog
from .spelling import Speller
from .text import fts_query, query_key
from .vector import OffVectorLayer, VectorLayer

SCHEMA_VERSION = "1"

_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keys (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    item_id TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
    id UNINDEXED, body, tokenize = 'porter unicode61'
);
"""


class StoreError(RuntimeError):
    """The database is unusable (no FTS5, wrong schema version)."""


class MemoryStore:
    def __init__(
        self, config: MemoryConfig | None = None, vector: VectorLayer | None = None
    ) -> None:
        self.config = config or MemoryConfig()
        self.vector: VectorLayer = vector or OffVectorLayer()
        target = str(self.config.db) if self.config.db else ":memory:"
        if self.config.db:
            self.config.db.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(target)
        self.receipts = ReceiptLog(self.config.receipts) if self.config.receipts else None
        self._open()

    # ---------------------------------------------------------------- setup
    def _open(self) -> None:
        try:
            self.db.executescript(_DDL)
        except sqlite3.OperationalError as exc:
            raise StoreError(f"SQLite has no FTS5 here: {exc}") from exc
        version = self._meta("schema_version")
        if version is None:
            self._set_meta("schema_version", SCHEMA_VERSION)
        elif version != SCHEMA_VERSION:
            raise StoreError(f"store schema {version}, this code reads {SCHEMA_VERSION}")
        glossary_hash = sha256_text(json.dumps(self.config.glossary.groups))
        stale_rows = self._meta("fts_rowid") != "items.seq"  # older stores: rowids not tied yet
        if self._meta("glossary_sha256") != glossary_hash or stale_rows:
            self._set_meta("glossary_sha256", glossary_hash)
            self._set_meta("fts_rowid", "items.seq")
            self.reindex()
        else:
            self._index_vector()
        self.db.commit()

    def _meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> MemoryStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ---------------------------------------------------------------- reads
    def canon(self, text: str) -> str:
        return self.config.glossary.apply(text)

    def speller(self) -> Speller:
        """The notes' word list for spelling fixes, rebuilt when notes are added."""
        stamp = self.db.execute("SELECT count(*), max(seq) FROM items").fetchone()
        if getattr(self, "_speller_stamp", None) != stamp:
            self._speller = Speller([i.text for i in self.items() if i.live])
            self._speller_stamp = stamp
        return self._speller

    def get(self, item_id: str) -> MemoryItem | None:
        row = self.db.execute("SELECT data FROM items WHERE id = ?", (item_id,)).fetchone()
        return MemoryItem.from_dict(json.loads(row[0])) if row else None

    def items(self) -> list[MemoryItem]:
        rows = self.db.execute("SELECT data FROM items ORDER BY seq").fetchall()
        return [MemoryItem.from_dict(json.loads(r[0])) for r in rows]

    def key(self, kind: str, key: str) -> str | None:
        row = self.db.execute(
            "SELECT item_id FROM keys WHERE kind = ? AND key = ?", (kind, key)
        ).fetchone()
        return row[0] if row else None

    def body(self, item_id: str) -> str:
        row = self.db.execute(  # by rowid (= items.seq): an index lookup, not a scan of fts
            "SELECT body FROM fts WHERE rowid = (SELECT seq FROM items WHERE id = ?)", (item_id,)
        ).fetchone()
        return row[0] if row else ""

    def search(self, canon_question: str, limit: int) -> list[tuple[str, float]]:
        match = fts_query(canon_question)
        if not match:
            return []
        rows = self.db.execute(
            "SELECT id, bm25(fts) FROM fts WHERE fts MATCH ? ORDER BY bm25(fts), id LIMIT ?",
            (match, limit),
        ).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def resolve(self, item_id: str) -> tuple[MemoryItem | None, list[str]]:
        """Follow ``superseded_by`` to the live item; returns it and the ids passed on the way."""
        seen: list[str] = []
        item = self.get(item_id)
        while item and item.status is ItemStatus.SUPERSEDED and item.superseded_by:
            if item.id in seen:
                break
            seen.append(item.id)
            item = self.get(item.superseded_by)
        return item, seen

    # ---------------------------------------------------------------- writes
    def add(self, item: MemoryItem, *, log: bool = True) -> None:
        self._insert(item)
        self.db.commit()
        if log:
            self.record({"kind": "write", "item_ids": [item.id], "status": item.status.value})

    def add_many(self, items: Iterable[MemoryItem]) -> int:
        """All in one transaction (one commit, not one per item); nothing is kept on an error."""
        count = 0
        try:
            for item in items:
                self._insert(item)
                count += 1
        except BaseException:
            self.db.rollback()
            raise
        self.db.commit()
        self._index_vector()
        self.record({"kind": "write", "count": count})
        return count

    def supersede(self, old_id: str, new: MemoryItem) -> None:
        old = self.get(old_id)
        if old is None:
            raise ItemError(f"no item {old_id} to supersede")
        if not old.live:
            raise ItemError(f"item {old_id} is {old.status.value}, not live")
        self.add(new, log=False)
        self._replace(old, ItemStatus.SUPERSEDED, superseded_by=new.id)
        self.db.commit()
        self.record({"kind": "supersede", "item_ids": [old_id, new.id]})

    def mark_stale(self, changed_files: Iterable[str]) -> list[str]:
        """Items that depend on any changed file go STALE; returns their ids."""
        changed = {_norm_path(f) for f in changed_files}
        hit = [it for it in self.items() if it.live and changed & {_norm_path(f) for f in it.files}]
        for item in hit:
            self._replace(item, ItemStatus.STALE)
        self.db.commit()
        ids = [it.id for it in hit]
        if ids:
            self.record({"kind": "stale", "item_ids": ids})
        return ids

    def mark_items_stale(self, item_ids: Iterable[str]) -> list[str]:
        """These live items go STALE (when Git says a file they cite changed since their commit)."""
        hit = [it for it in (self.get(i) for i in item_ids) if it is not None and it.live]
        for item in hit:
            self._replace(item, ItemStatus.STALE)
        self.db.commit()
        ids = [it.id for it in hit]
        if ids:
            self.record({"kind": "stale", "item_ids": ids})
        return ids

    def promote(self, question: str, item_id: str, source: str) -> bool:
        """Give a verified answer an exact key. False when promotion is off."""
        if source not in VERIFYING_SOURCES:
            raise ItemError(f"only {VERIFYING_SOURCES} may promote, got {source!r}")
        item = self.get(item_id)
        if item is None or not item.live:
            raise ItemError(f"item {item_id} is missing or not live")
        if not self.config.promote:
            return False
        qkey = query_key(self.canon(question))
        self.db.execute(
            "INSERT OR REPLACE INTO keys VALUES ('q', ?, ?, ?)", (qkey, item_id, source)
        )
        self.db.commit()
        self.record(
            {"kind": "promote", "item_ids": [item_id], "question_sha256": sha256_text(question)}
        )
        return True

    def reindex(self) -> None:
        """Rebuild the FTS5 bodies (after a glossary change) and the vector index."""
        self.db.execute("DELETE FROM fts")
        rows = [(seq, it.id, self.canon(it.text)) for seq, it in self._rows() if it.live]
        self.db.executemany("INSERT INTO fts (rowid, id, body) VALUES (?, ?, ?)", rows)
        self._index_vector()

    # ---------------------------------------------------------------- helpers
    def _insert(self, item: MemoryItem) -> None:
        if self.get(item.id) is not None:
            raise ItemError(f"item {item.id} exists; nothing is overwritten, supersede it")
        seq = self.db.execute(
            "INSERT INTO items (id, data) VALUES (?, ?)", (item.id, json.dumps(item.to_dict()))
        ).lastrowid
        self._put_keys(item)
        if item.live:
            self.db.execute(
                "INSERT INTO fts (rowid, id, body) VALUES (?, ?, ?)",
                (seq, item.id, self.canon(item.text)),
            )

    def _put_keys(self, item: MemoryItem) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO keys VALUES ('id', ?, ?, ?)",
            (item.id.lower(), item.id, item.source),
        )
        if item.status is ItemStatus.VERIFIED and item.error_fp:
            self.db.execute(
                "INSERT OR REPLACE INTO keys VALUES ('dead', ?, ?, ?)",
                (dead_key(item.error_fp, item.diff or ""), item.id, item.source),
            )

    def _replace(self, item: MemoryItem, status: ItemStatus, **changes: Any) -> None:
        data = {**item.to_dict(), "status": status.value, **changes}
        self.db.execute("UPDATE items SET data = ? WHERE id = ?", (json.dumps(data), item.id))
        self.db.execute(
            "DELETE FROM fts WHERE rowid = (SELECT seq FROM items WHERE id = ?)", (item.id,)
        )
        self.db.execute("DELETE FROM keys WHERE item_id = ? AND kind != 'id'", (item.id,))

    def _rows(self) -> list[tuple[int, MemoryItem]]:
        rows = self.db.execute("SELECT seq, data FROM items ORDER BY seq").fetchall()
        return [(r[0], MemoryItem.from_dict(json.loads(r[1]))) for r in rows]

    def _index_vector(self) -> None:
        if isinstance(self.vector, OffVectorLayer):
            return  # nothing to index: skip reading every item on each open
        live = [(it.id, it.text) for it in self.items() if it.live]
        self.vector.index(live)

    def record(self, record: dict[str, Any]) -> None:
        if self.receipts:
            self.receipts.append(record)


def dead_key(error_fp: str, diff: str) -> str:
    return f"{error_fp.lower()}|{diff.lower()}"


def _norm_path(path: str) -> str:
    return path.replace("\\", "/").removeprefix("./").lower()
