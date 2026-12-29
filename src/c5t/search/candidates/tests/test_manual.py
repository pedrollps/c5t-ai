"""Manual import: only what the human already saw; no network, no key."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.search.candidates import parse_candidates
from c5t.search.candidates.cli import main
from c5t.search.candidates.manual import manual_candidates


def test_extracts_links_and_ids_without_metadata(tmp_path: Path) -> None:
    text = """
    Fontes que eu vi no Perplexity:
    - https://arxiv.org/abs/2404.03647v2 (paper A)
    - https://doi.org/10.1000/XYZ.1
    - arxiv:2504.16074
    - 10.1000/abc
    - https://example.com/blog/post
    - https://arxiv.org/pdf/2404.03647.pdf (duplicado)
    - http://insecure.example/nope
    """
    got = manual_candidates(text, query="explicit CBF", retrieved_at="2026-12-09T00:00:00+00:00")
    assert [(c.source, c.source_id) for c in got] == [
        ("arxiv", "2404.03647"),
        ("doi", "10.1000/xyz.1"),
        ("arxiv", "2504.16074"),
        ("doi", "10.1000/abc"),
        ("web", "https://example.com/blog/post"),
    ]
    assert got[0].rank == 1 and got[-1].rank == 5
    assert got[0].url == "https://arxiv.org/abs/2404.03647v2"
    assert got[-1].unresolved is True
    assert all(c.metadata_source == "manual" and c.verified is False for c in got)


def test_cli_import_is_atomic_and_valid(tmp_path: Path) -> None:
    source = tmp_path / "perplexity.txt"
    source.write_text("https://arxiv.org/abs/2404.03647\nhttps://example.com/x\n", encoding="utf-8")
    out = tmp_path / "candidates.toml"
    assert main(["import", "--from", str(source), "--query", "q", "--out", str(out)]) == 0
    parsed = parse_candidates(out)
    assert [c.source for c in parsed] == ["arxiv", "web"]
    assert not list(tmp_path.glob(".*.tmp.toml"))


def test_no_links_is_refused(tmp_path: Path) -> None:
    source = tmp_path / "empty.txt"
    source.write_text("nothing here\n", encoding="utf-8")
    out = tmp_path / "candidates.toml"
    assert main(["import", "--from", str(source), "--out", str(out)]) == 2
    assert not out.exists()


def test_oversize_text_is_refused() -> None:
    with pytest.raises(Exception, match="exceeds"):
        manual_candidates("x" * 2_000_001)
