"""Dynamic context: before a turn, attention picks what from memory enters the working context.

The owner's picture (2026-12-25): memory is long-term storage, the context window is working
memory, and a small local model (tev1) is attention. Attention only chooses: the items go in
with their own words, never summarized or rewritten, and every turn logs what was let in, why,
and what was left out, so a missed fact shows whether attention left it out.

``StandInChooser`` (no model): confirmed items first, best coverage first, then hints, while
they fit the budget. ``TevChooser``: tev1 through llama.cpp's server, asked to pick ids from a
fixed list (a JSON schema whose ids are an enum), so it can only pick, never write.
"""

from __future__ import annotations

import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .galaxy import Galaxy

Pool = list[dict[str, Any]]
Picks = list[tuple[str, str]]


def tokens_of(text: str) -> int:
    return max(1, len(text) // 4)


class Chooser(Protocol):
    name: str

    def choose(self, question: str, pool: Pool, budget: int) -> Picks: ...


class StandInChooser:
    name = "stand-in"

    def choose(self, question: str, pool: Pool, budget: int) -> Picks:
        picked, used = [], 0
        for row in pool:
            cost = tokens_of(row["text"])
            if used + cost > budget:
                continue
            used += cost
            why = (
                f"confirmed, covers {row['coverage']:.0%} of the question's words"
                if row["confirmed"]
                else f"hint only, near on shelf {row.get('shelf')}"
            )
            picked.append((row["id"], why))
        return picked


class TevChooser:
    """tev1 on the PC through llama.cpp's server; it returns ids from the list, with a reason."""

    def __init__(self, base_url: str, model: str, timeout: float = 60.0) -> None:
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout
        self.name = f"tev:{model}"

    def choose(self, question: str, pool: Pool, budget: int) -> Picks:
        ids = [row["id"] for row in pool]
        schema = {
            "type": "object",
            "properties": {
                "pick": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"id": {"enum": ids}, "why": {"type": "string"}},
                        "required": ["id", "why"],
                    },
                }
            },
            "required": ["pick"],
        }
        listing = "\n".join(f"{r['id']}: {r['text'][:300]}" for r in pool)
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": f"Pick the items the next turn needs, within {budget} "
                        "tokens. Only pick ids from the list; never write anything else.",
                    },
                    {"role": "user", "content": f"Turn: {question}\n\nItems:\n{listing}"},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "pick", "schema": schema},
                },
            }
        )
        request = urllib.request.Request(  # noqa: S310 (a configured loopback server)
            f"{self.base_url}/v1/chat/completions",
            body.encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as answer:  # noqa: S310
            content = json.loads(answer.read())["choices"][0]["message"]["content"]
        return [(p["id"], p["why"]) for p in json.loads(content)["pick"] if p["id"] in ids]


def _pool(galaxy: Galaxy, question: str) -> Pool:
    found = galaxy.find(question)
    best_first = sorted(found["confirmed"], key=lambda r: -r["coverage"])
    pool = [r | {"confirmed": True} for r in best_first]
    seen = {r["id"] for r in pool}
    for hint in found["hints"]:
        item = galaxy.store.get(hint["id"])
        if item is not None and hint["id"] not in seen:
            row = {"id": item.id, "text": item.text, "confirmed": False, "shelf": hint["shelf"]}
            pool.append(row)
    return pool


def attend(
    galaxy: Galaxy, question: str, budget: int, chooser: Chooser, log: Path | None = None
) -> dict[str, Any]:
    """What enters the working context for this turn, word for word, and the log line."""
    pool = _pool(galaxy, question)
    by_id = {r["id"]: r for r in pool}
    picked = [(i, why) for i, why in chooser.choose(question, pool, budget) if i in by_id]
    let_in = _let_in(galaxy, picked, by_id)
    left_out = [r["id"] for r in pool if r["id"] not in {i for i, _ in picked}]
    line = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "question": question,
        "chooser": chooser.name,
        "budget": budget,
        "let_in": [{k: r[k] for k in ("id", "why", "confirmed", "shelf")} for r in let_in],
        "left_out": left_out,
    }
    _log(log, line)
    return line | {"let_in": let_in}


def _let_in(galaxy: Galaxy, picked: Picks, by_id: dict[str, dict[str, Any]]) -> list[dict]:
    """The picked notes word for word, each with its shelf (the pager's neighbours)."""
    shelf = galaxy.shelf_of([i for i, _ in picked])
    return [
        {
            "id": i,
            "why": why,
            "confirmed": by_id[i]["confirmed"],
            "shelf": shelf.get(i),
            "text": by_id[i]["text"],
        }
        for i, why in picked
    ]


def _log(log: Path | None, line: dict[str, Any]) -> None:
    """One line per turn: what attention let in, why, and what it left out (no item text)."""
    if log is None:
        return
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")


def make_chooser(cfg: dict) -> Chooser:
    """[attention] chooser = "stand-in" (default) or "tev" (base_url, model)."""
    if cfg.get("chooser", "stand-in") == "tev":
        return TevChooser(str(cfg["base_url"]), str(cfg["model"]))
    return StandInChooser()
