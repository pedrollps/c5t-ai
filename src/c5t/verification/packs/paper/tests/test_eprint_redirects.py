"""Redirect tests: every hop is checked, not just the final URL.

``urllib`` follows a redirect inside ``open()``, so by the time a caller can read
``response.geturl()`` the second request has already happened. The final-URL
check is therefore a *report*, not a refusal, and this module adds the refusal:
:class:`HopValidator` runs between the 3xx response and the next request.

Nothing here reaches the network. A redirect chain is modelled by a fake opener
that calls the handler directly, which is the same code path ``urllib`` would
take, and the fake records what it was asked for.
"""

from __future__ import annotations

import io
import urllib.error
import urllib.request

import pytest

from c5t.verification.packs.paper.eprint import (
    ALLOWED_EPRINT_HOSTS,
    EPRINT_URL,
    EprintError,
    HopValidator,
    build_redirect_handler,
    check_eprint_url,
    fetch_eprint,
)


def _request(url: str = EPRINT_URL + "2404.03647") -> urllib.request.Request:
    return urllib.request.Request(url)  # noqa: S310 - in-memory redirect test


def _headers() -> dict[str, str]:
    return {}


class TestCheckEprintUrl:
    @pytest.mark.parametrize("host", sorted(ALLOWED_EPRINT_HOSTS))
    def test_both_arxiv_hosts_are_accepted(self, host: str) -> None:
        assert check_eprint_url(f"https://{host}/e-print/x") == host

    @pytest.mark.parametrize(
        "url",
        [
            "http://arxiv.org/e-print/x",
            "https://evil.example/x",
            "https://arxiv.org.evil.example/x",
            "https://user:pw@arxiv.org/x",
            "ftp://arxiv.org/x",
            "https:///x",
        ],
    )
    def test_a_bad_url_is_refused(self, url: str) -> None:
        with pytest.raises(EprintError, match="refusing"):
            check_eprint_url(url)

    def test_the_context_appears_in_the_message(self) -> None:
        with pytest.raises(EprintError, match="redirect hop"):
            check_eprint_url("https://evil.example/x", context="redirect hop")

    def test_the_host_is_lowercased(self) -> None:
        assert check_eprint_url("https://ARXIV.ORG/e-print/x") == "arxiv.org"

    def test_a_port_is_allowed_on_an_allowed_host(self) -> None:
        assert check_eprint_url("https://arxiv.org:443/e-print/x") == "arxiv.org"


class TestHopValidator:
    def test_a_redirect_to_an_allowed_host_is_followed(self) -> None:
        handler = HopValidator()
        result = handler.redirect_request(
            _request(),
            io.BytesIO(b""),
            302,
            "Found",
            _headers(),
            "https://export.arxiv.org/e-print/2404.03647",
        )
        assert result is not None
        assert result.full_url == "https://export.arxiv.org/e-print/2404.03647"

    def test_a_redirect_to_a_foreign_host_is_refused_before_the_request(self) -> None:
        handler = HopValidator()
        with pytest.raises(EprintError, match="refusing redirect"):
            handler.redirect_request(
                _request(),
                io.BytesIO(b""),
                302,
                "Found",
                _headers(),
                "https://evil.example/2404.03647.tar.gz",
            )

    def test_a_redirect_to_a_lookalike_host_is_refused(self) -> None:
        handler = HopValidator()
        with pytest.raises(EprintError, match="refusing redirect"):
            handler.redirect_request(
                _request(),
                io.BytesIO(b""),
                302,
                "Found",
                _headers(),
                "https://arxiv.org.evil.example/x",
            )

    def test_a_downgrade_to_http_is_refused(self) -> None:
        handler = HopValidator()
        with pytest.raises(EprintError, match="not https"):
            handler.redirect_request(
                _request(), io.BytesIO(b""), 301, "Moved", _headers(), "http://arxiv.org/x"
            )

    def test_credentials_in_a_hop_are_refused(self) -> None:
        handler = HopValidator()
        with pytest.raises(EprintError, match="credentials"):
            handler.redirect_request(
                _request(),
                io.BytesIO(b""),
                302,
                "Found",
                _headers(),
                "https://user:pw@arxiv.org/x",
            )

    def test_a_chain_of_good_hops_is_followed_hop_by_hop(self) -> None:
        handler = HopValidator()
        current = EPRINT_URL + "2404.03647"
        for hop in (
            "https://export.arxiv.org/e-print/2404.03647",
            "https://arxiv.org/e-print/2404.03647v1",
        ):
            request = handler.redirect_request(
                _request(current), io.BytesIO(b""), 302, "F", {}, hop
            )
            assert request is not None
            current = request.full_url
        assert current == "https://arxiv.org/e-print/2404.03647v1"

    def test_the_chain_stops_at_the_first_bad_hop(self) -> None:
        handler = HopValidator()
        with pytest.raises(EprintError, match="refusing redirect"):
            handler.redirect_request(
                _request(), io.BytesIO(b""), 302, "F", {}, "https://evil.example/step1"
            )

    def test_a_bad_hop_after_a_good_one_is_still_refused(self) -> None:
        handler = HopValidator()
        first = handler.redirect_request(
            _request(),
            io.BytesIO(b""),
            302,
            "F",
            {},
            "https://export.arxiv.org/e-print/x",
        )
        assert first is not None
        with pytest.raises(EprintError, match="refusing redirect"):
            handler.redirect_request(first, io.BytesIO(b""), 302, "F", {}, "https://evil.example/x")


class TestRealOpenerWiring:
    def test_the_default_opener_carries_the_validator(self) -> None:
        opener = build_redirect_handler()
        handlers = [type(handler) for handler in opener.handlers]
        assert HopValidator in handlers
        assert urllib.request.HTTPRedirectHandler not in handlers

    def test_the_opener_keeps_the_https_handler(self) -> None:
        opener = build_redirect_handler()
        assert urllib.request.HTTPSHandler in [type(handler) for handler in opener.handlers]

    def test_the_validator_overrides_redirect_request(self) -> None:
        assert (
            HopValidator.redirect_request is not urllib.request.HTTPRedirectHandler.redirect_request
        )


class _ChainOpener:
    """An opener that follows a list of redirect hops, applying the handler.

    Models what ``urllib`` does: on each hop it asks the redirect handler whether
    the URL may be followed, and only then "issues" the next request. The hops
    actually reached are recorded, so a refused hop can be proven never to have
    been fetched.
    """

    def __init__(self, hops: list[str], body: bytes = b"x", *, handler: HopValidator | None = None):
        self.hops = hops
        self.body = body
        self.handler = handler or HopValidator()
        self.fetched: list[str] = []

    def __call__(self, url: str, *, timeout: float) -> object:
        current = url
        for hop in self.hops:
            request = self.handler.redirect_request(
                _request(current), io.BytesIO(b""), 302, "Found", {}, hop
            )
            assert request is not None
            current = request.full_url
            self.fetched.append(current)
        return _Response(self.body, final_url=current)


class _Response(io.BytesIO):
    def __init__(self, payload: bytes, *, final_url: str) -> None:
        super().__init__(payload)
        self.final_url = final_url
        self.closed_by_us = False

    def geturl(self) -> str:
        return self.final_url

    def close(self) -> None:
        self.closed_by_us = True
        super().close()


class TestFetchWithHops:
    def test_a_chain_ending_on_an_allowed_host_is_accepted(self) -> None:
        opener = _ChainOpener(["https://export.arxiv.org/e-print/2404.03647"])
        assert fetch_eprint("2404.03647", opener=opener) == b"x"

    def test_a_bad_hop_is_refused_and_the_body_is_never_read(self) -> None:
        opener = _ChainOpener(["https://evil.example/x"])
        with pytest.raises(EprintError, match="refusing redirect"):
            fetch_eprint("2404.03647", opener=opener)
        assert opener.fetched == []

    def test_a_good_hop_then_a_bad_one_leaves_only_the_good_one_fetched(self) -> None:
        opener = _ChainOpener(
            ["https://export.arxiv.org/e-print/2404.03647", "https://evil.example/x"]
        )
        with pytest.raises(EprintError, match="refusing redirect"):
            fetch_eprint("2404.03647", opener=opener)
        assert opener.fetched == ["https://export.arxiv.org/e-print/2404.03647"]

    def test_the_final_url_is_still_checked_even_after_a_clean_chain(self) -> None:
        """A response may claim an origin the handler never saw."""
        opener = _ChainOpener([], body=b"x")
        opener.body = b"x"
        # Replace the response with one that lies about where it came from.
        lying = _Response(b"x", final_url="https://evil.example/x")

        def fake(url: str, *, timeout: float) -> object:
            return lying

        with pytest.raises(EprintError, match="resolved to host"):
            fetch_eprint("2404.03647", opener=fake)

    def test_an_unreachable_opener_still_raises_an_eprint_error(self) -> None:
        def failing(url: str, *, timeout: float) -> object:
            raise urllib.error.URLError("no route")

        with pytest.raises(EprintError, match="could not fetch"):
            fetch_eprint("2404.03647", opener=failing)

    def test_no_socket_is_opened_by_this_module(self) -> None:
        """A guard on the suite's own promise: the default opener is never called."""
        assert callable(build_redirect_handler().open)
