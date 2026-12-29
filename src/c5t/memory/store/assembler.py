"""Builds the whole context one session hands to the next: L1, open handoffs, tries, code slices.

Same state, same bytes: the text holds no clock and its parts come in a fixed order, so an
equal state gives an equal context_hash. as_of_seq names the state it was built from (last
memory item, last try). At most 10 KB: what doesn't fit is cut from the end and listed, never
silently. Every part is scrubbed of secrets first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from c5t.core.hashing import sha256_text

from .attempts import Attempts
from .context import build_context
from .handoff import open_envelopes
from .scrubber import scrub
from .store import MemoryStore
from .symbols import slice_symbols

MAX_BYTES = 10 * 1024


@dataclass(frozen=True)
class Assembled:
    text: str
    context_hash: str
    as_of_seq: dict[str, int]
    size_bytes: int
    cut: list[str]
    missing_symbols: list[str]
    scrubbed: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Request:
    scope: str
    intent_id: str
    handoffs: Path | None = None
    symbols: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (file under root, names)
    root: Path = Path()
    max_bytes: int = MAX_BYTES


def _handoff_part(req: Request) -> list[str]:
    if req.handoffs is None:
        return []
    lines = []
    for env in open_envelopes(req.handoffs, req.intent_id):
        lines.append(f"- [{env.kind} {env.id}] from {env.from_agent}: {env.text}")
        if env.wish:
            lines.append(f"  wish: {env.wish}")
    return ["## Open handoffs", *lines] if lines else []


def _tries_part(attempts: Attempts, intent_id: str) -> list[str]:
    history = attempts.history(intent_id)
    if not history:
        return []
    lines = [f"## Tries at {intent_id} (brake at {attempts.brake_at})"]
    for h in history:
        error = f" error {h['error_fp']}" if h["error_fp"] else ""
        lines.append(f"- #{h['seq']} {h['outcome']} diff {h['diff_sha256'][:12]}{error}")
    if attempts.brake_on(intent_id):
        lines.append("- BRAKE ON: no more tries until the owner resets it")
    return lines


def _code_parts(req: Request) -> tuple[list[str], list[str]]:
    parts, missing = [], []
    for rel, names in req.symbols:
        try:
            found, gone = slice_symbols(req.root / rel, list(names), label=rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            missing.extend(f"{rel}:{n} ({type(exc).__name__})" for n in names)
            continue
        missing.extend(f"{rel}:{n}" for n in gone)
        parts += [
            f"### {s.file}:{s.start}-{s.end} {s.name}\n```python\n{s.text}\n```" for s in found
        ]
    return parts, missing


def assemble(store: MemoryStore, attempts: Attempts, req: Request) -> Assembled:
    l1 = build_context(store, req.scope).text
    fixed = [f"# c5t context: {req.intent_id} ({req.scope})"]
    if l1:
        fixed += ["## Fixed context (L1)", l1]
    fixed += _handoff_part(req) + _tries_part(attempts, req.intent_id)
    code, missing = _code_parts(req)
    pieces = ["\n".join(fixed)] + (["## Code", *code] if code else [])
    clean = [scrub(p, None) for p in pieces]
    text, cut = _fit([c.text for c in clean], req.max_bytes)
    seq = {"items": _items_seq(store), "attempts": attempts.last_seq()}
    digest = sha256_text(text)
    store.record({"kind": "assemble", "intent_id": req.intent_id, "context_hash": digest})
    found = [rule for c in clean for rule in c.found]
    return Assembled(text, digest, seq, len(text.encode()), cut, missing, found)


def _fit(pieces: list[str], max_bytes: int) -> tuple[str, list[str]]:
    kept, cut, size = [], [], 0
    for index, piece in enumerate(pieces):
        cost = len(piece.encode()) + 2
        if size + cost > max_bytes:
            cut.append(piece.splitlines()[0][:80] if index else "fixed context (over the cap)")
            continue
        kept.append(piece)
        size += cost
    return "\n\n".join(kept) + "\n", cut


def _items_seq(store: MemoryStore) -> int:
    return int(store.db.execute("SELECT COALESCE(MAX(seq), 0) FROM items").fetchone()[0])
