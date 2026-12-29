"""Tests for the allowed API hosts of the search libraries."""

import pytest

from c5t.search.sources.hosts import HostNotAllowedError, host_of, keep_link, require_api_host


def test_api_hosts_of_the_libraries_are_allowed():
    assert require_api_host("https://export.arxiv.org/api/query?{}") == "export.arxiv.org"
    assert require_api_host("https://api.crossref.org") == "api.crossref.org"
    assert require_api_host("https://api.openalex.org") == "api.openalex.org"
    assert require_api_host("https://api.semanticscholar.org") == "api.semanticscholar.org"


@pytest.mark.parametrize(
    "url",
    [
        "http://api.crossref.org",  # not https
        "https://api.crossref.org.evil.test",  # look-alike host
        "https://user@api.crossref.org",  # userinfo
        "https://api.crossref.org:8443",  # other port
        "https://mirror.example",  # not on the list
        "ftp://api.crossref.org",
    ],
)
def test_other_api_hosts_are_refused(url):
    with pytest.raises(HostNotAllowedError):
        require_api_host(url)


def test_keep_link():
    assert keep_link("https://arxiv.org/abs/2401.01234") == "https://arxiv.org/abs/2401.01234"
    assert keep_link("http://arxiv.org/abs/2401.01234") is None
    assert keep_link("https://publisher.example/a.pdf") is None
    assert keep_link(None) is None
    assert host_of("https://ArXiv.org/x") == "arxiv.org"
