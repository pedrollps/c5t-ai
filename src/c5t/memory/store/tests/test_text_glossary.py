"""Tests for text helpers and the glossary: tokens, queries, stems, phrases."""

from __future__ import annotations

import pytest

from c5t.memory.store.glossary import Glossary, GlossaryError, canonical_token
from c5t.memory.store.text import (
    estimate_tokens,
    fts_query,
    light_stem,
    norm_query,
    query_key,
    tokens,
)


def test_tokens_drop_stopwords_and_full_stops() -> None:
    assert tokens("What did ADR-0101 decide about the Kp.") == ["adr-0101", "decide", "kp"]


def test_norm_query_ignores_order_and_repeats() -> None:
    assert norm_query("ratio loop gain ratio") == norm_query("gain, ratio LOOP?")
    assert query_key("ratio loop gain") == query_key("Gain of the ratio loop")


def test_fts_query_quotes_every_word() -> None:
    assert fts_query('the "kp" gain') == '"gain" OR "kp"'
    assert fts_query("the of a") == ""


def test_light_stem() -> None:
    assert light_stem("settled") == "settl"
    assert light_stem("settles") == light_stem("settle" + "s")
    assert light_stem("gains") == "gain"
    assert light_stem("bus") == "bus"
    assert light_stem("2.5s") == "2.5s"


def test_estimate_tokens() -> None:
    assert estimate_tokens("x" * 40) == 11


def test_glossary_longest_phrase_wins() -> None:
    g = Glossary([["overshoot", "peak overshoot", "percent overshoot"]])
    assert g.apply("Peak overshoot and overshoot") == "g_overshoot and g_overshoot"
    assert len(g) == 1


def test_glossary_whole_words_only() -> None:
    g = Glossary([["kp", "proportional gain"]])
    assert g.apply("kph and Kp") == "kph and g_kp"


def test_glossary_needs_two_phrases() -> None:
    with pytest.raises(GlossaryError):
        Glossary([["alone"]])


def test_canonical_token() -> None:
    assert canonical_token(" State of Charge ") == "g_state_of_charge"


def test_glossary_from_toml(tmp_path) -> None:
    path = tmp_path / "g.toml"
    path.write_text('[[group]]\nphrases = ["soc", "state of charge"]\n', encoding="utf-8")
    assert Glossary.from_toml(path).apply("State of charge") == "g_soc"


@pytest.mark.parametrize(
    "body",
    ['[[group]]\nphrases = "soc"\n', "group = 3\n", "not toml [", "[[group]]\nphrases = [1, 2]\n"],
)
def test_glossary_from_toml_rejects_bad_files(tmp_path, body: str) -> None:
    path = tmp_path / "g.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(GlossaryError):
        Glossary.from_toml(path)


def test_portuguese_words_stay_whole_and_accents_fold() -> None:
    from c5t.memory.store.text import fold, tokens

    words = tokens("Quantos créditos de IA por mês o plano dá?")
    assert words == ["creditos", "ia", "mes", "plano"]  # "dá" folds to "da", a stop word
    assert tokens("tensão") == tokens("tensao") == ["tensao"]
    assert fold("ação") == "acao"
    assert tokens("The FX-2ND fixture v1.2.") == ["fx-2nd", "fixture", "v1.2"]
