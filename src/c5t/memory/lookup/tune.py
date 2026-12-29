"""Score a lookup setup on a question set, and sweep the not-found cut-off.

A question is ``{"q": ..., "gold": item id or null, "type": ..., "stale": old id?}``.
``gold: null`` means the right answer is "not found". Questions run in order; when the top
hit is the gold item the run promotes it (standing in for the judge), so later repeats of the
same question can land on L2. This is how the real eCVT questions tune the cut-off on the PC.
"""

from __future__ import annotations

import dataclasses
import json
import statistics
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, cast

from .config import MemoryConfig
from .items import MemoryItem
from .lookup import lookup
from .store import MemoryStore


def score_one(ids: Sequence[str], question: dict[str, Any]) -> dict[str, float]:
    gold = question.get("gold")
    top = ids[0] if ids else None
    if gold is None:
        right, in_five = not ids, not ids
    else:
        right, in_five = top == gold, gold in ids[:5]
    stale = question.get("stale")
    return {
        "acc@1": float(right),
        "hit@5": float(in_five),
        "wrong@1": float(bool(ids) and top != gold),
        "abstained": float(not ids),
        "stale@1": float(bool(stale) and top == stale),
    }


def _mean(rows: list[dict[str, float]]) -> dict[str, float]:
    if not rows:
        return {"n": 0}
    out = {key: round(sum(r[key] for r in rows) / len(rows), 4) for key in rows[0]}
    out["n"] = len(rows)
    return out


def evaluate(
    items: Iterable[MemoryItem], questions: Sequence[dict[str, Any]], config: MemoryConfig
) -> dict[str, Any]:
    """Run every question against a fresh in-memory store built from ``items``."""
    config = dataclasses.replace(config, db=None, receipts=None)
    rows: list[dict[str, float]] = []
    by_type: dict[str, list[dict[str, float]]] = {}
    layers: dict[str, dict[str, int]] = {}
    latency: list[float] = []
    with MemoryStore(config) as store:
        store.add_many(items)
        for question in questions:
            start = time.perf_counter()
            result = lookup(store, question["q"], 5)
            latency.append((time.perf_counter() - start) * 1000)
            row = score_one(result.ids, question)
            rows.append(row)
            kind = question.get("type", "all")
            by_type.setdefault(kind, []).append(row)
            per = layers.setdefault(kind, {})
            per[result.layer] = per.get(result.layer, 0) + 1
            gold = question.get("gold")
            if gold and result.ids[:1] == [gold]:
                store.promote(question["q"], gold, "judge")
    overall = _mean(rows)
    overall["latency_ms_p50"] = round(statistics.median(latency), 3) if latency else 0.0
    return {
        "cutoff": config.not_found_cutoff,
        "coverage_stem": config.coverage_stem,
        "glossary_groups": len(config.glossary),
        "overall": overall,
        "by_type": {kind: _mean(r) for kind, r in sorted(by_type.items())},
        "layers": layers,
    }


def sweep(
    items: Sequence[MemoryItem],
    questions: Sequence[dict[str, Any]],
    config: MemoryConfig,
    cutoffs: Iterable[float],
) -> list[dict[str, Any]]:
    """One ``evaluate`` per cut-off, for picking the value on real questions."""
    return [
        evaluate(items, questions, dataclasses.replace(config, not_found_cutoff=c)) for c in cutoffs
    ]


class SetError(ValueError):
    """An items or questions file is unusable."""


def _load_list(path: str, key: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SetError(f"cannot read {path}: {exc}") from exc
    rows = cast(dict[str, Any], data).get(key) if isinstance(data, dict) else data
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in cast(list[Any], rows)):
        raise SetError(f"{path}: expected a list of objects (or {{'{key}': [...]}})")
    return cast(list[dict[str, Any]], rows)


def load_items(path: str) -> list[MemoryItem]:
    return [MemoryItem.from_dict(row) for row in _load_list(path, "items")]


def load_questions(path: str) -> list[dict[str, Any]]:
    rows = _load_list(path, "questions")
    for number, row in enumerate(rows, start=1):
        if not isinstance(row.get("q"), str) or not row["q"].strip():
            raise SetError(f"{path}: question {number} has no 'q' text")
    return rows
