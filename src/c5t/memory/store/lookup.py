"""Layered lookup: L2 exact keys first, then L3 keyword search, then "not found".

Order of a lookup:

1. L2 by id: an item id written in the question (``ADR-0101``, ``EQ-03``). A superseded id
   is followed to the item that replaced it.
2. L2 by dead-end key: two hex fingerprints in the question (error and diff). If the pair
   is not in memory the exact answer is "never tried", and the search is skipped.
3. L2 by question key: the normalized question was promoted after a verified answer.
4. L3: FTS5 over live items (verified and unverified), with the vector layer merged in when
   one is plugged in. The best hit must cover ``not_found_cutoff`` of the question's content
   words, or the answer is "not found". Memory never hands back "the closest thing" just to
   have something.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from c5t.core.hashing import sha256_text

from .items import ItemStatus
from .store import MemoryStore, dead_key
from .text import light_stem, query_key, tokens
from .vector import rrf

HEX_RX = re.compile(r"^[0-9a-f]{8,64}$")
NOT_FOUND_NEXT = "not in memory: use search, or ask the owner"


@dataclass(frozen=True)
class Hit:
    id: str
    layer: str
    status: str
    kind: str
    source: str
    commit: str | None
    text: str
    score: float | None = None
    via: list[str] = field(default_factory=list)

    @property
    def candidate(self) -> bool:
        """L3 hits and unverified items are candidates with a source, never facts."""
        return self.layer == "L3" or self.status != ItemStatus.VERIFIED.value


@dataclass(frozen=True)
class LookupResult:
    question_sha256: str
    layer: str
    reason: str
    hits: list[Hit]
    cutoff: float
    coverage: float | None = None
    spelled: dict[str, str] = field(default_factory=dict)  # mistyped word -> the notes' word

    @property
    def found(self) -> bool:
        return bool(self.hits)

    @property
    def ids(self) -> list[str]:
        return [h.id for h in self.hits]

    def to_dict(self, with_text: bool = True) -> dict[str, Any]:
        hits = []
        for hit in self.hits:
            data = asdict(hit)
            data["candidate"] = hit.candidate
            if not with_text:
                data.pop("text")
            hits.append(data)
        out: dict[str, Any] = {
            "question_sha256": self.question_sha256,
            "found": self.found,
            "layer": self.layer,
            "reason": self.reason,
            "cutoff": self.cutoff,
            "coverage": self.coverage,
            "hits": hits,
        }
        if self.spelled:
            out["spelled"] = self.spelled
        if not self.found:
            out["next"] = NOT_FOUND_NEXT
        return out


def lookup(store: MemoryStore, question: str, k: int | None = None) -> LookupResult:
    k = k or store.config.top_k
    result = _lookup(store, question, k)
    store.record(
        {
            "kind": "lookup",
            "question_sha256": result.question_sha256,
            "layer": result.layer,
            "reason": result.reason,
            "cutoff": result.cutoff,
            "coverage": result.coverage,
            "hits": [{"id": h.id, "layer": h.layer, "score": h.score} for h in result.hits],
        }
    )
    return result


def _lookup(store: MemoryStore, question: str, k: int) -> LookupResult:
    qsha = sha256_text(question)
    cutoff = store.config.not_found_cutoff
    words = tokens(question)
    for step in (_by_id, _by_dead_end, _by_question_key):
        found = step(store, question, words, k)
        if found is not None:
            layer, reason, hits = found
            return LookupResult(qsha, layer, reason, hits, cutoff)
    return _by_search(store, question, k, qsha)


def _hit(store: MemoryStore, item_id: str, layer: str, score: float | None = None) -> Hit | None:
    item, via = store.resolve(item_id)
    if item is None or not item.live:
        return None
    return Hit(
        id=item.id,
        layer=layer,
        status=item.status.value,
        kind=item.kind,
        source=item.source,
        commit=item.commit,
        text=item.text,
        score=score,
        via=via,
    )


Step = tuple[str, str, list[Hit]] | None


def _by_id(store: MemoryStore, _q: str, words: list[str], k: int) -> Step:
    hits: list[Hit] = []
    for word in words:
        item_id = store.key("id", word)
        hit = _hit(store, item_id, "L2") if item_id else None
        if hit and hit.id not in {h.id for h in hits}:
            hits.append(hit)
    return ("L2", "id", hits[:k]) if hits else None


def _by_dead_end(store: MemoryStore, _q: str, words: list[str], _k: int) -> Step:
    fingerprints = [w for w in words if HEX_RX.match(w)]
    if len(fingerprints) < 2:
        return None
    for error_fp in fingerprints:
        for diff in fingerprints:
            item_id = store.key("dead", dead_key(error_fp, diff))
            hit = _hit(store, item_id, "L2") if item_id else None
            if hit:
                return ("L2", "dead_end", [hit])
    return ("L2", "dead_end_never_tried", [])


def _by_question_key(store: MemoryStore, question: str, _w: list[str], _k: int) -> Step:
    item_id = store.key("q", query_key(store.canon(question)))
    hit = _hit(store, item_id, "L2") if item_id else None
    return ("L2", "question_key", [hit]) if hit else None


def _question(store: MemoryStore, question: str) -> tuple[str, dict[str, str]]:
    """The question after the glossary, and after the spelling fix when that is on."""
    canon_q = store.canon(question)
    return store.speller().correct(canon_q) if store.config.spelling else (canon_q, {})


def _by_search(store: MemoryStore, question: str, k: int, qsha: str) -> LookupResult:
    cfg = store.config
    canon_q, spelled = _question(store, question)
    scored = store.search(canon_q, cfg.l3_candidates)
    scores = dict(scored)
    ranked = [item_id for item_id, _ in scored]
    extra = store.vector.search(question, cfg.l3_candidates)
    if extra:
        ranked = rrf([ranked, [item_id for item_id, _ in extra]], limit=cfg.l3_candidates)
    if not ranked:
        return LookupResult(qsha, "none", "no_match", [], cfg.not_found_cutoff, 0.0, spelled)
    cover = coverage(canon_q, store.body(ranked[0]), cfg.coverage_stem)
    if cfg.not_found_cutoff and cover < cfg.not_found_cutoff:
        cut = cfg.not_found_cutoff
        return LookupResult(qsha, "none", "below_cutoff", [], cut, cover, spelled)
    hits = [h for h in (_hit(store, i, "L3", scores.get(i)) for i in ranked[:k]) if h]
    return LookupResult(qsha, "L3", "search", hits, cfg.not_found_cutoff, cover, spelled)


def coverage(canon_question: str, canon_text: str, stem: bool = False) -> float:
    """Share of the question's content words that appear in the text (0..1)."""
    q_words = set(tokens(canon_question))
    t_words = set(tokens(canon_text))
    if stem:
        q_words = {light_stem(w) for w in q_words}
        t_words = {light_stem(w) for w in t_words}
    return round(len(q_words & t_words) / max(1, len(q_words)), 4)
