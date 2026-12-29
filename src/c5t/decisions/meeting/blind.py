"""Blind review panel: reviewers judge work under aliases; who wrote what shows only at the end.

How it stays blind and checkable:
- each piece of work gets an alias (A, B, ...) in a shuffled order; author names, model names and
  "Name [MODEL]" labels are cut out of the text a reviewer sees;
- a reviewer never gets their own model's work (reviewer is not author);
- the alias map is committed at the start as sha256(salt + map), so the reveal can be checked
  against what was fixed before anyone voted;
- the map is revealed only after every reviewer has voted on every piece they were given.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import string
from dataclasses import dataclass, field

from .errors import RuleError

LABEL = re.compile(r"^\s*[\w.-]+ \[[^\]\n]+\]\s*$", re.MULTILINE)
VERDICTS = ("accept", "revise", "reject")


@dataclass(frozen=True)
class Work:
    author: str  # seat or tool name
    model: str
    text: str


@dataclass(frozen=True)
class Vote:
    reviewer: str
    alias: str
    verdict: str
    reason: str


@dataclass
class BlindPanel:
    works: tuple[Work, ...]
    reviewers: dict[str, str]  # reviewer name -> model
    salt: str = field(default_factory=lambda: secrets.token_hex(16))
    _alias: dict[str, int] = field(default_factory=dict)
    votes: list[Vote] = field(default_factory=list)

    def __post_init__(self) -> None:
        if len(self.works) > len(string.ascii_uppercase):
            raise RuleError("a blind panel takes at most 26 pieces of work")
        order = list(range(len(self.works)))
        secrets.SystemRandom().shuffle(order)
        self._alias = {string.ascii_uppercase[i]: n for i, n in enumerate(order)}
        for name, model in self.reviewers.items():
            if not self.packet(name):
                raise RuleError(f"reviewer {name} ({model}) wrote every piece: nothing to review")

    def commitment(self) -> str:
        """sha256 over the salt and the alias map, published before any vote."""
        return hashlib.sha256(
            (self.salt + json.dumps(self._map(), sort_keys=True)).encode()
        ).hexdigest()

    def packet(self, reviewer: str) -> list[dict[str, str]]:
        """What the reviewer sees: alias and cleaned text, never their own model's work."""
        model = self.reviewers.get(reviewer)
        if model is None:
            raise RuleError(f"{reviewer} is not on the panel")
        out = []
        for alias in sorted(self._alias):
            work = self.works[self._alias[alias]]
            if work.model != model:
                out.append({"alias": alias, "text": self.clean(work.text)})
        return out

    def clean(self, text: str) -> str:
        """Cut label lines and every author or model name of the panel out of the text."""
        text = LABEL.sub("", text)
        names = {w.author for w in self.works} | {w.model for w in self.works}
        for name in sorted((n for n in names if n), key=len, reverse=True):
            text = re.sub(re.escape(name), "[author]", text, flags=re.IGNORECASE)
        return text.strip()

    def vote(self, reviewer: str, alias: str, verdict: str, reason: str) -> Vote:
        if verdict not in VERDICTS:
            raise RuleError(f"verdict must be one of {VERDICTS}")
        if not reason.strip():
            raise RuleError("a vote needs a reason")
        if alias not in {p["alias"] for p in self.packet(reviewer)}:
            raise RuleError(f"{reviewer} was not given {alias}")
        if any(v.reviewer == reviewer and v.alias == alias for v in self.votes):
            raise RuleError(f"{reviewer} already voted on {alias}")
        vote = Vote(reviewer, alias, verdict, reason.strip())
        self.votes.append(vote)
        return vote

    def missing(self) -> list[tuple[str, str]]:
        done = {(v.reviewer, v.alias) for v in self.votes}
        want = [(r, p["alias"]) for r in self.reviewers for p in self.packet(r)]
        return [pair for pair in want if pair not in done]

    def reveal(self) -> dict:
        """The alias map, the salt and every vote; refused until every vote is in."""
        if self.missing():
            raise RuleError(f"votes still missing: {self.missing()}")
        tally = {alias: {v: 0 for v in VERDICTS} for alias in self._alias}
        for v in self.votes:
            tally[v.alias][v.verdict] += 1
        return {
            "salt": self.salt,
            "map": self._map(),
            "commitment": self.commitment(),
            "tally": tally,
            "votes": [v.__dict__ for v in self.votes],
        }

    def _map(self) -> dict[str, dict[str, str]]:
        return {
            a: {"author": self.works[n].author, "model": self.works[n].model}
            for a, n in sorted(self._alias.items())
        }


def check_reveal(revealed: dict, commitment: str) -> bool:
    """True when the revealed map is the one committed before the votes."""
    data = revealed["salt"] + json.dumps(revealed["map"], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest() == commitment
