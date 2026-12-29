"""Tests for style.py: schema, defaults, refusals."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.packs.writing.result import BadInputError
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import write_style


def test_builtin_standin_reads() -> None:
    style = load_style("builtin:standin")
    assert style.stand_in
    assert style.annex.caption == "Anexo A"
    assert [c.header for c in style.annex.columns][:3] == ["ID", "Afirmação", "Camada"]
    assert style.annex.result_words["HYPOTHESIS"] == "HYPOTHESIS"
    assert style.numbers.max_decimals is None
    assert style.engine().argv[0] == "pdflatex"
    assert style.source_hash.startswith("sha256:")


def test_unknown_key_refused(tmp_path: Path) -> None:
    path = write_style(tmp_path, "s.toml", {"[figures]": '[figures]\ncolour = "red"'})
    with pytest.raises(BadInputError, match="figures"):
        load_style(path)


def test_result_words_must_differ(tmp_path: Path) -> None:
    path = write_style(tmp_path, "s.toml", {'FAIL = "FAIL"': 'FAIL = "PASS"'})
    with pytest.raises(BadInputError, match="own word"):
        load_style(path)


def test_missing_engine(tmp_path: Path) -> None:
    path = write_style(tmp_path, "s.toml", {'engine = "pdflatex"': 'engine = "lualatex"'})
    with pytest.raises(BadInputError, match="lualatex"):
        load_style(path).engine()


def test_unreadable_and_unknown_builtin(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text("[style\n", encoding="utf-8")
    with pytest.raises(BadInputError, match="can't read style"):
        load_style(bad)
    with pytest.raises(BadInputError, match="no built-in style"):
        load_style("builtin:nope")


def test_relative_to_base(tmp_path: Path) -> None:
    write_style(tmp_path, "s.toml", {})
    assert load_style("s.toml", tmp_path).name == "standin-ecvt"
