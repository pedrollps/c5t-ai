"""keywords gives the same words as counting words(text) one by one, on tricky text."""

from __future__ import annotations

from collections import Counter

from c5t.search.index.words import keywords, words

TEXTS = [
    "The gears and gear ratios: ratios, RATIOS, ratio. Glass glasses bass.",
    "ares are is its does dos os o a as asses class classes",
    "torque_nm torque-nm v1.2 v1.2s 3.14 x x x y y z",
    "",
    "ss s is as us bus buses gas gases",
]


def _slow(text: str, top: int) -> list[str]:
    counts = Counter(words(text))
    return [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]


def test_keywords_match_the_word_by_word_count() -> None:
    for text in TEXTS:
        for top in (1, 3, 25):
            assert keywords(text, top) == _slow(text, top), text


def test_python_and_rust_counters_agree() -> None:
    from c5t.search.index import words as w

    fast = w._fast_counter()
    if fast is None:
        import pytest

        pytest.skip("Rust word counter (index-rs) not installed")
    for text in TEXTS:
        for top in (1, 3, 25):
            assert fast(text, top) == w._keywords_py(text, top), text


def test_portuguese_words_stay_whole() -> None:
    from c5t.search.index.words import fold, keywords, words

    assert words("A tensão e a corrente") == ["tensao", "corrente"]
    assert fold("Ação") == "acao" and fold("plain") == "plain"
    assert keywords("Tensão tensão tensao corrente", 1) == ["tensao"]
