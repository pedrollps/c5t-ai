"""Tests for search candidates: DOI and arXiv ids, title keys, match keys."""

import pytest

from c5t.search.sources.candidate import (
    Candidate,
    arxiv_id_from_doi,
    normalize_arxiv_id,
    normalize_doi,
    title_key,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("10.5555/ABC.1", "10.5555/abc.1"),
        ("https://doi.org/10.5555/abc.1", "10.5555/abc.1"),
        ("http://dx.doi.org/10.5555/abc.1", "10.5555/abc.1"),
        ("doi:10.5555/abc.1 ", "10.5555/abc.1"),
        ("not a doi", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_doi(raw, expected):
    assert normalize_doi(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2401.01234", "2401.01234"),
        ("2401.01234v3", "2401.01234"),
        ("http://arxiv.org/abs/2401.01234v2", "2401.01234"),
        ("https://arxiv.org/pdf/2401.01234v2.pdf", "2401.01234"),
        ("arXiv:2401.01234", "2401.01234"),
        ("physics/0101001v1", "physics/0101001"),
        ("math.CA/0101001", "math.ca/0101001"),
        ("https://example.org/abs/2401.01234", None),
        ("12345", None),
        (None, None),
    ],
)
def test_normalize_arxiv_id(raw, expected):
    assert normalize_arxiv_id(raw) == expected


def test_arxiv_datacite_doi_becomes_arxiv_id():
    assert arxiv_id_from_doi("10.48550/arxiv.2401.01234") == "2401.01234"
    cand = Candidate(title="T", doi="https://doi.org/10.48550/arXiv.2401.01234")
    assert cand.doi is None
    assert cand.arxiv_id == "2401.01234"
    assert cand.key == "arxiv:2401.01234"


def test_title_key_ignores_case_accents_and_punctuation():
    assert title_key("Período do Pêndulo: Simples!") == "periodo do pendulo simples"
    assert title_key("  ") is None


def test_key_priority_and_match_keys():
    cand = Candidate(
        title="A  title", year=2020, doi="10.5555/x", arxiv_id="2001.00001", openalex_id="W1"
    )
    assert cand.title == "A title"
    assert cand.key == "doi:10.5555/x"
    assert cand.match_keys() == {
        "doi:10.5555/x",
        "arxiv:2001.00001",
        "openalex:W1",
        "title:a title|2020",
    }
    assert Candidate(title="Only title").key == "title:only title|"
    assert Candidate(title="T", s2_id="abc").key == "s2:abc"
