"""The page table: one stable address per memory note, mapped to its file, page, hash and size.

An address is given once and never reused (SQLite AUTOINCREMENT), so a log line that names
p000042 still means the same note after rebuilds, edits and deletions. When a note's text
changes, or it goes stale or is superseded, its address stays, its row is updated and it is
marked changed, so a cached copy can be dropped (like a page whose disk copy was rewritten).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from c5t.core.hashing import sha256_text
from c5t.memory.store.items import MemoryItem
from c5t.memory.store.store import MemoryStore

DDL = """
CREATE TABLE IF NOT EXISTS page_table (
    vaddr INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT UNIQUE NOT NULL,
    file TEXT NOT NULL,
    page INTEGER NOT NULL,
    sha TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    live INTEGER NOT NULL,
    changed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS page_meta (k TEXT PRIMARY KEY, v INTEGER NOT NULL);
INSERT OR IGNORE INTO page_meta VALUES ('items_version', 0);
CREATE TRIGGER IF NOT EXISTS page_items_ins AFTER INSERT ON items BEGIN
    UPDATE page_meta SET v = v + 1 WHERE k = 'items_version'; END;
CREATE TRIGGER IF NOT EXISTS page_items_upd AFTER UPDATE ON items BEGIN
    UPDATE page_meta SET v = v + 1 WHERE k = 'items_version'; END;
CREATE TRIGGER IF NOT EXISTS page_items_del AFTER DELETE ON items BEGIN
    UPDATE page_meta SET v = v + 1 WHERE k = 'items_version'; END;
"""
LABEL_RX = re.compile(r"^p(\d{6,})$")
_PAGE_RX = re.compile(r"-(\d+)$")


@dataclass(frozen=True)
class Page:
    vaddr: int
    item_id: str
    file: str
    page: int
    sha: str
    tokens: int
    live: bool
    changed: bool

    @property
    def label(self) -> str:
        return label(self.vaddr)


def label(vaddr: int) -> str:
    """How an address is written in prompts and logs: p000042."""
    return f"p{vaddr:06d}"


def parse(text: str) -> int | None:
    """The address in p000042, or None."""
    match = LABEL_RX.match(text.strip())
    return int(match.group(1)) if match else None


def tokens_of(text: str) -> int:
    """About 4 characters a token, the same count the memory store uses."""
    return max(1, len(text) // 4)


class AddressTable:
    """The page table, kept in the memory store's own SQLite file."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store
        store.db.executescript(DDL)

    def sync(self) -> dict[str, int]:
        """Give new notes an address and update changed ones; nothing is ever renumbered."""
        known = {r[0]: r[1] for r in self.store.db.execute("SELECT item_id, sha FROM page_table")}
        new = changed = 0
        for item in sorted(self.store.items(), key=lambda i: i.id):
            sha = sha256_text(item.text)
            if item.id not in known:
                self._insert(item, sha)
                new += 1
            elif known[item.id] != sha:
                self.store.db.execute(
                    "UPDATE page_table SET sha=?, tokens=?, live=?, changed=1 WHERE item_id=?",
                    (sha, tokens_of(item.text), int(item.live), item.id),
                )
                changed += 1
            else:  # a note that went stale or was superseded counts as changed too
                self.store.db.execute(
                    "UPDATE page_table SET live=?, changed=MAX(changed, live != ?) WHERE item_id=?",
                    (int(item.live), int(item.live), item.id),
                )
        self.store.db.commit()
        total = self.store.db.execute("SELECT count(*) FROM page_table").fetchone()[0]
        return {"new": new, "changed": changed, "total": total}

    def _insert(self, item: MemoryItem, sha: str) -> None:
        self.store.db.execute(
            "INSERT INTO page_table (item_id, file, page, sha, tokens, live) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (item.id, _file(item), _page(item), sha, tokens_of(item.text), int(item.live)),
        )

    def version(self) -> int:
        """Goes up on every note added, edited or removed (SQLite triggers on the notes table)."""
        return self.store.db.execute(
            "SELECT v FROM page_meta WHERE k = 'items_version'"
        ).fetchone()[0]

    def get(self, vaddr: int) -> Page | None:
        row = self.store.db.execute("SELECT * FROM page_table WHERE vaddr = ?", (vaddr,)).fetchone()
        return _row(row)

    def of(self, item_id: str) -> Page | None:
        row = self.store.db.execute(
            "SELECT * FROM page_table WHERE item_id = ?", (item_id,)
        ).fetchone()
        return _row(row)

    def next_page(self, vaddr: int) -> list[int]:
        """The address of the same file's next page, if there is one."""
        row = self.store.db.execute(
            "SELECT b.vaddr FROM page_table a JOIN page_table b "
            "ON b.file = a.file AND b.page = a.page + 1 WHERE a.vaddr = ? AND a.file != ''",
            (vaddr,),
        ).fetchone()
        return [row[0]] if row else []

    def pages(self) -> list[Page]:
        rows = self.store.db.execute("SELECT * FROM page_table ORDER BY vaddr").fetchall()
        return [p for p in (_row(r) for r in rows) if p]

    def text(self, vaddr: int) -> str:
        """The note's current text (what a page-in copies into the working context)."""
        page = self.get(vaddr)
        item = self.store.get(page.item_id) if page else None
        return item.text if item else ""


def _row(row: tuple | None) -> Page | None:
    if row is None:
        return None
    vaddr, item_id, file, page, sha, tokens, live, changed = row
    return Page(vaddr, item_id, file, page, sha, tokens, bool(live), bool(changed))


def _file(item: MemoryItem) -> str:
    if item.files:
        return item.files[0]
    return str(item.extra.get("file", ""))


def _page(item: MemoryItem) -> int:
    if "page" in item.extra:
        return int(item.extra["page"])
    match = _PAGE_RX.search(item.id)
    return int(match.group(1)) if match else 0
