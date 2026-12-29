"""Synonym groups: every phrase of a group is rewritten to one canonical token.

The glossary is applied to stored text and to questions before both L2 keys and L3 search,
so "peak overshoot" and "percent overshoot" meet on the same token. It is the main tuning
knob for reworded questions; groups live in a TOML file so they can change without code.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, cast


class GlossaryError(ValueError):
    """The glossary file or a group in it is unusable."""


def canonical_token(head: str) -> str:
    return "g_" + re.sub(r"\W+", "_", head.strip().lower()).strip("_")


class Glossary:
    """Ordered rewrite rules, longest phrase first, whole words only, case-insensitive."""

    def __init__(self, groups: Iterable[Sequence[str]] = ()) -> None:
        self.groups: list[list[str]] = []
        rules: list[tuple[re.Pattern[str], str, int]] = []
        for group in groups:
            phrases = [p.strip() for p in group if p and p.strip()]
            if len(phrases) < 2:
                raise GlossaryError(f"a group needs at least two phrases: {list(group)!r}")
            self.groups.append(phrases)
            canon = canonical_token(phrases[0])
            for phrase in phrases:
                pattern = re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE)
                rules.append((pattern, canon, len(phrase)))
        rules.sort(key=lambda rule: -rule[2])
        self._rules = [(pattern, canon) for pattern, canon, _ in rules]

    def __len__(self) -> int:
        return len(self.groups)

    def apply(self, text: str) -> str:
        for pattern, canon in self._rules:
            text = pattern.sub(canon, text)
        return text

    @classmethod
    def from_toml(cls, path: str | Path) -> Glossary:
        """Read ``[[group]]`` tables, each with ``phrases = [...]``. The first phrase names it."""
        try:
            data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise GlossaryError(f"cannot read glossary {path}: {exc}") from exc
        groups = data.get("group", [])
        if not isinstance(groups, list):
            raise GlossaryError("glossary must hold [[group]] tables")
        phrases: list[list[str]] = []
        for number, group in enumerate(cast(list[Any], groups), start=1):
            value = cast(dict[str, Any], group).get("phrases") if isinstance(group, dict) else None
            if not isinstance(value, list) or not all(
                isinstance(p, str) for p in cast(list[Any], value)
            ):
                raise GlossaryError(f"group {number}: phrases must be a list of strings")
            phrases.append(cast(list[str], value))
        return cls(phrases)
