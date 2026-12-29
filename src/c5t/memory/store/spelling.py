"""Fix a mistyped question word to the nearest word the notes use ("sobrepco" -> "sobrepico").

Only words of 5 or more letters that no note contains are touched, and only when one known word
is close enough (difflib ratio 0.85 or more, same first letter, length within 2). Numbers, ids
and words the notes already use are never changed, so a correct question gives the same answer
as before. The word list is built from the live notes and rebuilt when notes change.
"""

from __future__ import annotations

import difflib
from collections import defaultdict

from .text import tokens

MIN_LEN = 5
CUTOFF = 0.85


class Speller:
    """The notes' own words, grouped by first letter, and the fix for one question."""

    def __init__(self, texts: list[str]) -> None:
        self.known: set[str] = set()
        for text in texts:
            self.known.update(tokens(text))
        self.by_start: dict[str, list[str]] = defaultdict(list)
        for word in sorted(self.known):
            if len(word) >= MIN_LEN and word.isalpha():
                self.by_start[word[0]].append(word)

    def fix(self, word: str) -> str:
        """The known word this one was meant to be, or the word itself."""
        if len(word) < MIN_LEN or not word.isalpha() or word in self.known:
            return word
        near = [w for w in self.by_start.get(word[0], ()) if abs(len(w) - len(word)) <= 2]
        best = difflib.get_close_matches(word, near, n=1, cutoff=CUTOFF)
        return best[0] if best else word

    def correct(self, text: str) -> tuple[str, dict[str, str]]:
        """The question with unknown words fixed, and what was changed (word -> fix)."""
        changed = {w: f for w in tokens(text) if (f := self.fix(w)) != w}
        if not changed:
            return text, {}
        return " ".join(changed.get(w, w) for w in tokens(text)), changed
