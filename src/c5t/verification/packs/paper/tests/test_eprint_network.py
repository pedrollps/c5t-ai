"""Transport tests: the fetch is bounded, timed, and stays on arXiv.

Every test hands ``fetch_eprint`` a fake opener, so nothing here touches a
socket. The fake models the parts of a real response the function is allowed to
trust: ``read`` and ``geturl`` — the latter because a redirect is followed
*before* the caller sees anything, so ``geturl()`` is the only statement about
where the bytes actually came from.
"""

from __future__ import annotations

import io
import urllib.error

import pytest

from c5t.verification.packs.paper.eprint import (
    ALLOWED_EPRINT_HOSTS,
    EPRINT_URL,
    FETCH_TIMEOUT_SECONDS,
    MAX_EPRINT_BYTES,
    EprintError,
    fetch_eprint,
)


class FakeResponse(io.BytesIO):
    """A minimal response: bytes, a final URL, and a record of being closed."""

    def __init__(self, payload: bytes, *, final_url: str = EPRINT_URL + "2404.03647") -> None:
        super().__init__(payload)
        self.final_url = final_url
        self.closed_by_us = False

    def geturl(self) -> str:
        return self.final_url

    def close(self) -> None:
        self.closed_by_us = True
        super().close()


class RecordingOpener:
    """An opener that records every call and returns one prepared response."""

    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[tuple[str, float]] = []

    def __call__(self, url: str, *, timeout: float) -> object:
        self.calls.append((url, timeout))
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response


class TestTimeout:
    def test_a_timeout_is_passed_to_the_opener(self) -> None:
        opener = RecordingOpener(FakeResponse(b"x"))
        fetch_eprint("2404.03647", opener=opener)
        assert opener.calls[0][1] == FETCH_TIMEOUT_SECONDS

    def test_default_timeout_is_30_seconds(self) -> None:
        assert FETCH_TIMEOUT_SECONDS == 30.0

    def test_the_timeout_can_be_overridden(self) -> None:
        opener = RecordingOpener(FakeResponse(b"x"))
        fetch_eprint("2404.03647", opener=opener, timeout=5.5)
        assert opener.calls[0][1] == 5.5

    def test_a_timed_out_request_becomes_an_eprint_error(self) -> None:
        opener = RecordingOpener(TimeoutError("timed out"))
        with pytest.raises(EprintError, match="could not fetch"):
            fetch_eprint("2404.03647", opener=opener)

    def test_a_url_error_becomes_an_eprint_error(self) -> None:
        opener = RecordingOpener(urllib.error.URLError("no route to host"))
        with pytest.raises(EprintError, match="could not fetch"):
            fetch_eprint("2404.03647", opener=opener)


class TestStrictId:
    @pytest.mark.parametrize(
        "valid",
        ["2404.03647", "2404.03647v2", "2504.16074", "hep-th/9901001", "math.AG/0601001v3"],
    )
    def test_canonical_ids_are_accepted(self, valid: str) -> None:
        opener = RecordingOpener(FakeResponse(b"x"))
        fetch_eprint(valid, opener=opener)
        assert opener.calls[0][0] == EPRINT_URL + valid

    @pytest.mark.parametrize(
        "hostile",
        [
            "",
            " ",
            " 2404.03647",
            "2404.03647 ",
            "../2404.03647",
            "2404.03647/../../etc",
            "2404.03647?x=1",
            "2404.03647#frag",
            "https://evil.example/x",
            "2404.03647123",
            "240403647",
            "2404.03647" + chr(92) + "x",
            "hep-th/990100",
            "hep_th/9901001",
            "2404.03647vx",
            "".join(chr(0xFF10 + int(d)) for d in "2404") + ".03647",  # fullwidth
        ],
    )
    def test_non_canonical_ids_are_refused_before_the_request(self, hostile: str) -> None:
        opener = RecordingOpener(FakeResponse(b"x"))
        with pytest.raises(EprintError, match="invalid arXiv id"):
            fetch_eprint(hostile, opener=opener)
        assert opener.calls == []


class TestFinalUrl:
    def test_a_redirect_to_another_host_is_refused(self) -> None:
        response = FakeResponse(b"x", final_url="https://evil.example/2404.03647.tar.gz")
        with pytest.raises(EprintError, match="resolved to host"):
            fetch_eprint("2404.03647", opener=RecordingOpener(response))

    def test_a_redirect_to_a_lookalike_host_is_refused(self) -> None:
        response = FakeResponse(b"x", final_url="https://arxiv.org.evil.example/e-print/2404.03647")
        with pytest.raises(EprintError, match="resolved to host"):
            fetch_eprint("2404.03647", opener=RecordingOpener(response))

    @pytest.mark.parametrize("host", ["arxiv.org", "export.arxiv.org"])
    def test_both_allowed_hosts_are_accepted(self, host: str) -> None:
        final = f"https://{host}/e-print/2404.03647"
        result = fetch_eprint(
            "2404.03647", opener=RecordingOpener(FakeResponse(b"x", final_url=final))
        )
        assert result == b"x"

    def test_the_allowed_host_set_is_exactly_arxiv(self) -> None:
        assert frozenset({"arxiv.org", "export.arxiv.org"}) == ALLOWED_EPRINT_HOSTS

    def test_a_downgrade_to_http_is_refused(self) -> None:
        response = FakeResponse(b"x", final_url="http://arxiv.org/e-print/2404.03647")
        with pytest.raises(EprintError, match="not https"):
            fetch_eprint("2404.03647", opener=RecordingOpener(response))

    def test_credentials_in_the_final_url_are_refused(self) -> None:
        response = FakeResponse(b"x", final_url="https://user:pw@arxiv.org/e-print/2404.03647")
        with pytest.raises(EprintError, match="credentials"):
            fetch_eprint("2404.03647", opener=RecordingOpener(response))

    def test_a_response_without_geturl_is_refused(self) -> None:
        class NoUrl(io.BytesIO):
            pass

        with pytest.raises(EprintError, match="geturl"):
            fetch_eprint("2404.03647", opener=RecordingOpener(NoUrl(b"x")))

    def test_an_empty_final_url_is_refused(self) -> None:
        with pytest.raises(EprintError, match="empty final URL"):
            fetch_eprint("2404.03647", opener=RecordingOpener(FakeResponse(b"x", final_url="")))

    def test_the_original_url_is_https(self) -> None:
        assert EPRINT_URL.startswith("https://")


class TestByteLimit:
    def test_a_body_over_the_limit_is_refused(self) -> None:
        with pytest.raises(EprintError, match=r"over the .* limit"):
            fetch_eprint("2404.03647", opener=RecordingOpener(FakeResponse(b"x" * 64)), max_bytes=8)

    def test_a_body_exactly_at_the_limit_is_accepted(self) -> None:
        body = b"x" * 8
        assert (
            fetch_eprint("2404.03647", opener=RecordingOpener(FakeResponse(body)), max_bytes=8)
            == body
        )

    def test_default_limit_is_50_mb(self) -> None:
        assert MAX_EPRINT_BYTES == 50 * 1024 * 1024

    def test_the_reader_stops_early_instead_of_buffering_everything(self) -> None:
        """A hostile body must not be read to the end before being refused."""

        class Endless(io.BytesIO):
            def __init__(self) -> None:
                super().__init__(b"")
                self.bytes_served = 0
                self.finished = False

            def read(self, size: int = -1) -> bytes:
                if self.finished:
                    return b""
                self.bytes_served += size
                return b"z" * size

            def geturl(self) -> str:
                return EPRINT_URL + "2404.03647"

        response = Endless()
        with pytest.raises(EprintError, match=r"over the .* limit"):
            fetch_eprint("2404.03647", opener=RecordingOpener(response), max_bytes=1024)
        # Bounded: one MB chunk is enough to prove the body is too big.
        assert response.bytes_served <= 2048

    def test_the_response_is_closed_even_when_the_body_is_rejected(self) -> None:
        response = FakeResponse(b"x" * 64)
        with pytest.raises(EprintError):
            fetch_eprint("2404.03647", opener=RecordingOpener(response), max_bytes=8)
        assert response.closed_by_us

    def test_the_response_is_closed_when_the_final_url_is_rejected(self) -> None:
        response = FakeResponse(b"x", final_url="https://evil.example/x")
        with pytest.raises(EprintError):
            fetch_eprint("2404.03647", opener=RecordingOpener(response))
        assert response.closed_by_us
