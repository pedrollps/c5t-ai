"""Tests for merging duplicates and reading and writing candidate files."""

from pathlib import Path

import pytest

from c5t.search.sources import candidates_file
from c5t.search.sources.candidate import Candidate
from c5t.search.sources.dedupe import drop_locked, merge_duplicates
from c5t.search.sources.sources import locked_keys
from c5t.search.sources.tests.conftest import FIXTURES


def test_merge_by_doi_arxiv_and_title():
    a = Candidate(title="Paper", year=2024, arxiv_id="2401.01234", found_by=["arxiv"])
    b = Candidate(title="Paper", year=2024, doi="10.5555/p", venue="J", found_by=["crossref"])
    c = Candidate(
        title="Paper",
        year=2024,
        doi="10.5555/p",
        arxiv_id="2401.01234",
        openalex_id="W1",
        found_by=["openalex"],
    )
    d = Candidate(title="Other", year=2020, found_by=["crossref"])
    e = Candidate(title="other", year=2020, found_by=["openalex"])
    merged = merge_duplicates([a, b, c, d, e])
    assert len(merged) == 2
    paper = next(m for m in merged if m.doi)
    assert paper.found_by == ["arxiv", "crossref", "openalex"]
    assert (paper.arxiv_id, paper.openalex_id, paper.venue) == ("2401.01234", "W1", "J")
    other = next(m for m in merged if not m.doi)
    assert other.found_by == ["crossref", "openalex"]


def test_same_title_other_year_is_not_merged():
    merged = merge_duplicates([Candidate(title="T", year=2020), Candidate(title="T", year=2021)])
    assert len(merged) == 2


def test_drop_locked():
    keys = locked_keys(FIXTURES / "sources.toml")
    assert "doi:10.5555/locked.source.1999" in keys
    assert "title:the pendulum as a timekeeper|1999" in keys
    new, locked = drop_locked(
        [Candidate(title="x", doi="10.5555/LOCKED.source.1999"), Candidate(title="y")], keys
    )
    assert [c.title for c in new] == ["y"]
    assert [c.title for c in locked] == ["x"]


def test_sources_reader_is_tolerant(tmp_path: Path):
    path = tmp_path / "sources.toml"
    path.write_text(
        '[sources.pend]\narxiv = "2401.01234v1"\n[other.deep.entry]\neprint = "physics/0101001"\n',
        encoding="utf-8",
    )
    assert locked_keys(path) == {"arxiv:2401.01234", "arxiv:physics/0101001"}
    assert locked_keys(tmp_path / "missing.toml") == set()
    assert locked_keys(None) == set()


def test_candidates_file_round_trip_and_stable(tmp_path: Path):
    cands = [
        Candidate(
            title='Quote " and \\ back\tslash',
            authors=["Ana", "Zoë"],
            year=2024,
            doi="10.5555/p",
            found_by=["crossref"],
        )
    ]
    out = tmp_path / "c" / "candidates.toml"
    text = candidates_file.write(out, cands, query="pendulum")
    assert candidates_file.write(out, cands, query="pendulum") == text
    query, back = candidates_file.read(out)
    assert query == "pendulum"
    assert back == cands
    assert 'key = "doi:10.5555/p"' in text


def test_candidates_file_rejects_other_schema(tmp_path: Path):
    path = tmp_path / "x.toml"
    path.write_text('schema = "something/else"\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"not a c5t\.search\.candidates/1"):
        candidates_file.read(path)
