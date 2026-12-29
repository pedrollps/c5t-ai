"""Our routing rules, applied in a fixed order for each user turn:

1. helper: the turn starts with `@name` and `name` is a configured helper -> that helper,
   no router call. Other `@words` (file mentions) are plain text.
2. pinned: the same turn was already decided (tool-call follow-ups) -> same model.
3. rule: the first `[[rules]]` pattern that matches the last user message -> its model.
4. router: the local model's pick, if it answers, the pick is configured and its
   confidence reaches `router.min_confidence`.
5. fallback: `worker.default_model`, with the reason the router was not used.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from dataclasses import asdict, dataclass, replace
from typing import Any

from .config import Config
from .messages import last_user_text, turn_key
from .router import RouterAnswer, RouterClient, read_status

HELPER_CALL = re.compile(r"^\s*@([a-z][a-z0-9-]*)(?:\s+|$)(.*)", re.DOTALL)
PIN_LIMIT = 256


@dataclass(frozen=True)
class Decision:
    kind: str  # "worker" or "helper"
    model: str
    source: str  # helper | pinned | rule | router | fallback | review | rotation | scheduler
    turn_key: str = ""
    confidence: float | None = None
    reason: str = ""
    helper: str = ""
    text: str = ""  # the request text with a helper call stripped

    def record(self) -> dict[str, object]:
        out = asdict(self)
        out.pop("text")
        out.pop("turn_key")
        return out


class PinStore:
    """Last decisions by turn key, bounded, safe across threads."""

    def __init__(self, limit: int = PIN_LIMIT) -> None:
        self._items: OrderedDict[str, Decision] = OrderedDict()
        self._limit = limit
        self._lock = threading.Lock()

    def get(self, key: str) -> Decision | None:
        with self._lock:
            found = self._items.get(key)
            if found is not None:
                self._items.move_to_end(key)
            return found

    def put(self, key: str, decision: Decision) -> None:
        with self._lock:
            self._items[key] = decision
            self._items.move_to_end(key)
            while len(self._items) > self._limit:
                self._items.popitem(last=False)


class Chooser:
    def __init__(self, config: Config, router: RouterClient, pins: PinStore | None = None):
        self.config = config
        self.router = router
        self.pins = pins or PinStore()

    def decide(self, messages: list[dict[str, Any]]) -> tuple[Decision, RouterAnswer | None]:
        text = last_user_text(messages)
        helper = self.helper_call(text)
        if helper is not None:
            return helper, None
        key = turn_key(messages)
        pinned = self.pins.get(key)
        if pinned is not None:
            return replace(pinned, source="pinned"), None
        decision, answer = self._fresh(key, text)
        self.pins.put(key, decision)
        return decision, answer

    def helper_call(self, text: str) -> Decision | None:
        match = HELPER_CALL.match(text)
        if not match or match.group(1) not in self.config.helpers:
            return None
        name, rest = match.group(1), match.group(2).strip()
        entry = self.config.helpers[name]
        return Decision("helper", entry.model, "helper", helper=name, text=rest)

    def _fresh(self, key: str, text: str) -> tuple[Decision, RouterAnswer | None]:
        for rule in self.config.rules:
            if rule.pattern.search(text):
                return Decision("worker", rule.model, "rule", key, text=text), None
        answer = self.router.choose(text, read_status(self.config.router.status_command))
        if answer.ok and (answer.confidence or 0.0) >= self.config.router.min_confidence:
            return Decision(
                "worker", answer.model, "router", key, answer.confidence, text=text
            ), answer
        reason = answer.reason or "router_low_confidence"
        fallback = Decision(
            "worker",
            self.config.default_model,
            "fallback",
            key,
            answer.confidence,
            reason,
            text=text,
        )
        return fallback, answer

    def reviewer_for(self, author: str) -> Decision:
        """A different model reviews the author's work (author != reviewer)."""
        others = [m for m in self.config.models if m.name != author]
        if not others:
            raise ValueError("no model other than the author is configured")
        chosen = next((m for m in others if m.review), others[0])
        return Decision("worker", chosen.name, "review", reason=f"reviews {author}")
