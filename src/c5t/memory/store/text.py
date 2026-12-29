"""Tokens, normalized question keys and the FTS5 query string.

All of it is deterministic and stdlib only, so the same question always gives the same key.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

_EN = """a an the and or of to in on at for with by from is are was were be been being do does did
what when where who whom which why how that this these those it its he she they them his her their
i you we me my our your has have had not no yes as if then than so but about into over under after
before during can could would should will shall may might must there here also just only any some
all each"""
# Portuguese function words (the owner's notes and plans are mostly in Portuguese), written folded
_PT = """o os um uma uns umas de do da dos das no na nos nas em ao aos pelo pela pelos pelas por
para com sem sob sobre entre ate e ou mas que se nao nem ja tambem como mais menos muito
muitos pouco qual quais quanto quantos quanta quantas quando onde quem porque porque sao
era foi foram ser esta estao estava este isto essa esse isso aquele aquela aquilo seu
sua seus suas meu minha nosso nossa lhe lhes ele ela eles elas eu tu voce voces nos ha
tem ter tinha vai vao pode podem deve devem"""
STOPWORDS = frozenset((_EN + " " + _PT).split())

# Any letter or digit starts a word (so "créditos" stays whole), then letters, digits, _ - .
TOKEN_RX = re.compile(r"[^\W_][\w\-\.]*")
_SUFFIXES = ("ing", "ed", "es", "s")


def fold(word: str) -> str:
    """Accents off ("tensão" -> "tensao"), the way SQLite FTS5's unicode61 tokenizer folds them."""
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


def tokens(text: str) -> list[str]:
    """Lower-case content words, accents folded: English and Portuguese stop words dropped, a
    trailing full stop removed. Measured Dec 26 on 72 questions over the owner's real plans: the old
    ASCII-only split ("créditos" -> "cr", "ditos") gave acc@1 0.43; this gives 0.53, and the 165
    English synthetic questions give exactly the same numbers as before."""
    out = []
    for raw in TOKEN_RX.findall(text):
        word = fold(raw.lower()).strip(".")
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
