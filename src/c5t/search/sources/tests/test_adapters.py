"""Adapters run through the real libraries, fed with fixture responses."""

from urllib.parse import urlsplit

from c5t.search.sources.adapters import (
    ADAPTERS,
    arxiv_source,
    crossref_source,
    openalex_source,
    s2_source,
)
from c5t.search.sources.hosts import API_HOSTS
from c5t.search.sources.tests.conftest import fixture_json


def _hosts(urls):
    return {urlsplit(u).hostname for u in urls}


def test_registry_names():
    assert set(ADAPTERS) == {"arxiv", "crossref", "openalex", "semantic_scholar"}


def test_arxiv_through_arxiv_py(served):
    urls = served("arxiv_feed.xml")
    cands = arxiv_source.search("pendulum period", 2)
    assert _hosts(urls) <= API_HOSTS and urls
    first, second = cands
    assert first.title == "Large-amplitude corrections to the period of a simple pendulum"
    assert first.authors == ["Ana Example", "Bruno Sample"]
    assert (first.year, first.doi, first.arxiv_id) == (2024, "10.5555/pendulum.2024", "2401.01234")
    assert first.url == "https://arxiv.org/abs/2401.01234"
    assert first.venue == "Test Journal of Mechanics 1 (2024) 1-9"
    assert (second.arxiv_id, second.venue, second.doi) == ("physics/0101001", "arXiv", None)
    assert all(c.found_by == ["arxiv"] for c in cands)


def test_crossref_through_habanero(served):
    urls = served("crossref_works.json")
    cands = crossref_source.search("pendulum period", 4)
    assert _hosts(urls) == {"api.crossref.org"}
    assert [c.doi for c in cands] == ["10.5555/pendulum.2024", "10.5555/locked.source.1999"]
    first, second = cands
    assert first.authors == ["Ana Example", "Bruno Sample"]
    assert (first.year, first.venue) == (2024, "Test Journal of Mechanics")
    assert first.url == "https://doi.org/10.5555/pendulum.2024"
    assert second.year == 1999  # issued is empty, so published-print is used
    assert second.authors == ["Test Consortium"]


def test_openalex_through_pyalex(served):
    urls = served("openalex_works.json")
    cands = openalex_source.search("pendulum period", 3)
    assert _hosts(urls) == {"api.openalex.org"}
    first, second, third = cands
    assert (first.openalex_id, first.doi, first.arxiv_id) == (
        "W1000000001",
        "10.5555/pendulum.2024",
        "2401.01234",
    )
    assert first.pdf_url == "https://arxiv.org/pdf/2401.01234"
    assert second.arxiv_id == "physics/0101001"
    assert second.pdf_url is None  # http link dropped by the allowlist
    assert third.pdf_url is None  # publisher host is not on the link allowlist
    assert third.venue is None and third.authors == []


def test_semantic_scholar_mapping():
    cands = s2_source.search("q", 5, fetch=lambda _q, _n: fixture_json("s2_search.json")["data"])
    first, second = cands
    assert (first.doi, first.arxiv_id, first.s2_id) == (
        "10.5555/pendulum.2024",
        "2401.01234",
        "0123456789abcdef0123456789abcdef01234567",
    )
    assert first.url.startswith("https://www.semanticscholar.org/paper/")
    assert second.venue is None and second.doi is None


def test_limit_is_respected_and_bad_records_skipped():
    items = fixture_json("crossref_works.json")["message"]["items"]
    assert len(crossref_source.search("q", 1, fetch=lambda _q, _n: items)) == 1
    assert crossref_source.to_candidate({"DOI": "10.5555/x"}) is None
    assert openalex_source.to_candidate({"display_name": "No id"}) is None
    assert s2_source.to_candidate({"title": "No id"}) is None
