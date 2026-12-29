"""Turn text into the plain search words that indexes and questions are compared by."""

from __future__ import annotations

import heapq
import os
import re
import unicodedata
from collections import Counter
from functools import lru_cache

WORD = re.compile(r"[a-z0-9][a-z0-9_.-]*[a-z0-9]|[a-z0-9]")

STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
        "o",
        "a",
        "os",
        "as",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "e",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "um",
        "uma",
        "para",
        "por",
        "com",
        "que",
        "qual",
        "quais",
        "onde",
        "como",
        "se",
        "ao",
        "aos",
        "pelo",
        "pela",
        "foi",
        "ser",
        "esta",
        "tem",
    ]
)


@lru_cache(maxsize=1 << 16)
def _plain(raw: str) -> str:
    """One found word as a search word: '' for a stopword, a plural 's' cut from 4+ letters."""
    if raw in STOP:
        return ""
    return raw[:-1] if len(raw) > 3 and raw.endswith("s") and not raw.endswith("ss") else raw


def fold(text: str) -> str:
    """Lower case with accents off ("Tensão" -> "tensao"), so Portuguese words stay whole.

    Until Dec 26 the words were ASCII only, so "tensão" was cut into "tens" and "o". Text that
    is already plain ASCII skips the work, so English sources cost nothing more.
    """
    low = text.lower()
    if low.isascii():
        return low
    return "".join(c for c in unicodedata.normalize("NFKD", low) if not unicodedata.combining(c))


def words(text: str) -> list[str]:
    """Lower-case words of text, accents off, stopwords out, a plural 's' cut from 4+ letters."""
    return [w for w in map(_plain, WORD.findall(fold(text))) if w]


def _keywords_py(text: str, top: int) -> list[str]:
    """The top most frequent words of text, ties broken alphabetically.

    Counts the found words in C first, then drops stopwords and folds plurals per distinct
    word, not per occurrence: the same answer as counting ``words(text)``, about 30% faster
    on the index build's hot spot (one call per section).
    """
    counts = Counter(WORD.findall(fold(text)))
    for raw in counts.keys() & STOP:
        del counts[raw]
    for raw in [r for r in counts if len(r) > 3 and r[-1] == "s" and r[-2] != "s"]:
        counts[raw[:-1]] += counts.pop(raw)
    ranked = heapq.nsmallest(top, counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [w for w, _ in ranked]


def keywords(text: str, top: int) -> list[str]:
    """The top most frequent words of text, ties broken alphabetically (Rust when installed)."""
    return _FAST(text, top) if _FAST else _keywords_py(text, top)


def _fast_counter():
    """The optional Rust word counter (index-rs, same answers, about 3x faster), or None."""
    if os.environ.get("C5T_INDEX_PURE_PYTHON"):
        return None
    try:
        from c5t_index_words import keywords as fast
    except ImportError:
        return None
    return fast


_FAST = _fast_counter()


def overlap(question: list[str], target: set[str]) -> float:
    """Share of the question's distinct words found in target (0 when the question is empty)."""
    asked = set(question)
    if not asked:
        return 0.0
    return len(asked & target) / len(asked)
