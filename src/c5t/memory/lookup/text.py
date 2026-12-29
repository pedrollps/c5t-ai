"""Tokens, normalized question keys and the FTS5 query string.

All of it is deterministic and stdlib only, so the same question always gives the same key.
"""

from __future__ import annotations

import hashlib
import re

STOPWORDS = frozenset(
    """a an the and or of to in on at for with by from is are was were be been being do does did
what when where who whom which why how that this these those it its he she they them his her their
i you we me my our your has have had not no yes as if then than so but about into over under after
before during can could would should will shall may might must there here also just only any some
all each""".split()  # noqa: SIM905 (easier to read as words)
)

TOKEN_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-\.]*")
_SUFFIXES = ("ing", "ed", "es", "s")


def tokens(text: str) -> list[str]:
    """Lower-case content words: stopwords dropped, a trailing full stop removed."""
    out: list[str] = []
    for raw in TOKEN_RX.findall(text):
        word = raw.lower().strip(".")
        if word and word not in STOPWORDS:
            out.append(word)
    return out


def light_stem(word: str) -> str:
    """Strip one common English ending (-ing, -ed, -es, -s) from words longer than 4 letters.

    Only used for the not-found cut-off when ``coverage_stem`` is on, so that "settled" and
    "settle" count as the same word. FTS5 itself uses the porter stemmer.
    """
    if len(word) <= 4 or not word.isalpha():
        return word
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def norm_query(text: str) -> str:
    """Normalized form of a question: sorted unique content words."""
    return " ".join(sorted(set(tokens(text))))


def query_key(text: str) -> str:
    """sha256 of the normalized question, the L2 key a verified answer is stored under."""
    return hashlib.sha256(norm_query(text).encode()).hexdigest()


def fts_query(text: str) -> str:
    """FTS5 MATCH string: every content word quoted and joined with OR."""
    words = sorted(set(tokens(text)))
    return " OR ".join('"' + w.replace('"', "") + '"' for w in words)


def estimate_tokens(text: str) -> int:
    """Rough token count (4 characters per token), used for the L1 budget."""
    return len(text) // 4 + 1
