"""E-print tests: bytes in, TeX out — with a fake opener, never the network."""

from __future__ import annotations

import io
import tarfile
from collections.abc import Callable
from typing import Any

import pytest

from c5t.verification.packs.paper.eprint import (
    EPRINT_URL,
    MAX_EPRINT_BYTES,
    EprintError,
    extract_tex,
    fetch_eprint,
)

#: One backslash, so the TeX literals below stay readable inside a Python file.
BS = chr(92)

PLAIN_TEX = chr(10).join(
    [
        BS + "documentclass{article}",
        BS + "begin{document}",
        BS + "section{Control}" + BS + "label{eq:c}",
        BS + "end{document}",
        "",
    ]
)


def _tex(name: str) -> bytes:
    """A minimal TeX body whose section is ``name``, as bytes."""
    return (BS + "section{" + name + "}").encode()


def _tar(members: dict[str, bytes], *, mode: str = "w:gz") -> bytes:
    """Build a tar archive in memory from ``{name: content}``."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for name, content in members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class _FakeResponse(io.BytesIO):
    """What ``urlopen`` returns: a readable, closable stream with a final URL.

    ``geturl`` is part of the contract the code under test relies on — a
    redirect is followed before the caller sees anything, so the final URL is
    the only evidence of where the bytes came from.
    """

    def __init__(self, payload: bytes, *, final_url: str = EPRINT_URL + "2404.03647") -> None:
        super().__init__(payload)
        self.final_url = final_url
        self.closed_by_us = False

    def geturl(self) -> str:
        return self.final_url

    def close(self) -> None:
        self.closed_by_us = True
        super().close()


def _opener(payload: bytes, *, record: list[str] | None = None) -> Callable[..., Any]:
    """An opener returning ``payload``; optionally records the URL it was given."""
    response = _FakeResponse(payload)

    def opener(url: str, *, timeout: float) -> _FakeResponse:
        if record is not None:
            record.append(url)
        return response

    return opener


class TestFetch:
    def test_requests_the_eprint_endpoint_for_the_id(self) -> None:
        urls: list[str] = []
        payload = fetch_eprint("2404.03647", opener=_opener(PLAIN_TEX.encode(), record=urls))
        assert payload == PLAIN_TEX.encode()
        assert urls == [EPRINT_URL + "2404.03647"]

    def test_response_is_closed_after_reading(self) -> None:
        response = _FakeResponse(b"x")
        fetch_eprint("2404.03647", opener=lambda url, *, timeout: response)
        assert response.closed_by_us

    def test_oversized_body_is_refused(self) -> None:
        with pytest.raises(EprintError, match=r"over the .* limit"):
            fetch_eprint("2404.03647", opener=_opener(b"x" * 64), max_bytes=8)

    def test_limit_is_50_mb_by_default(self) -> None:
        assert MAX_EPRINT_BYTES == 50 * 1024 * 1024

    @pytest.mark.parametrize("bad", ["", "  ", "../etc", "a/b", "24 04"])
    def test_invalid_id_is_refused_before_the_request(self, bad: str) -> None:
        def opener(url: str, *, timeout: float) -> Any:  # pragma: no cover
            raise AssertionError("opener must not be called for an invalid id")

        with pytest.raises(EprintError, match="invalid arXiv id"):
            fetch_eprint(bad, opener=opener)

    def test_transport_failure_becomes_an_eprint_error(self) -> None:
        def opener(url: str, *, timeout: float) -> Any:
            raise OSError("connection refused")

        with pytest.raises(EprintError, match="could not fetch"):
            fetch_eprint("2404.03647", opener=opener)


class TestExtractPlainTex:
    def test_plain_tex_body_is_accepted(self) -> None:
        fetched = extract_tex(PLAIN_TEX.encode(), "2404.03647")
        assert fetched.tex_text == PLAIN_TEX
        assert fetched.source_id == "2404.03647"
        assert fetched.member_name is None
        # The raw bytes are kept so a digest can describe the artifact, not the text.
        assert fetched.raw_tex_bytes == PLAIN_TEX.encode()

    def test_latin1_accented_tex_still_decodes(self) -> None:
        payload = (BS + "documentclass{article} % Dinamica").encode("latin-1")
        assert "Dinamica" in extract_tex(payload, "x").tex_text

    def test_html_is_rejected(self) -> None:
        with pytest.raises(EprintError, match="HTML page"):
            extract_tex(b"<!DOCTYPE html><html><body>nope</body></html>", "x")

    def test_uppercase_html_is_rejected(self) -> None:
        with pytest.raises(EprintError, match="HTML page"):
            extract_tex(b"<HTML><HEAD></HEAD></HTML>", "x")

    def test_empty_body_is_rejected(self) -> None:
        with pytest.raises(EprintError, match="is empty"):
            extract_tex(b"   ", "x")

    def test_body_that_is_neither_tar_nor_tex_is_rejected(self) -> None:
        with pytest.raises(EprintError, match="neither a tar archive nor TeX source"):
            extract_tex(b"PK" + bytes([3, 4]) + b" binary junk", "x")


class TestExtractArchive:
    def test_tar_gz_with_main_tex_is_accepted(self) -> None:
        payload = _tar({"main.tex": PLAIN_TEX.encode(), "refs.bib": b"@x{}"})
        fetched = extract_tex(payload, "2404.03647")
        assert fetched.tex_text == PLAIN_TEX
        assert fetched.member_name == "main.tex"

    def test_uncompressed_tar_is_accepted(self) -> None:
        payload = _tar({"main.tex": PLAIN_TEX.encode()}, mode="w")
        assert extract_tex(payload, "x").tex_text == PLAIN_TEX

    def test_main_tex_wins_over_an_alphabetically_earlier_file(self) -> None:
        payload = _tar({"aaa.tex": _tex("aaa"), "main.tex": _tex("main")})
        assert extract_tex(payload, "x").tex_text == _tex("main").decode()

    def test_nested_main_tex_is_recognised_by_basename(self) -> None:
        payload = _tar({"src/main.tex": _tex("nested"), "z.tex": _tex("z")})
        fetched = extract_tex(payload, "x")
        assert fetched.tex_text == _tex("nested").decode()
        assert fetched.member_name == "src/main.tex"

    def test_first_tex_alphabetically_wins_without_main(self) -> None:
        payload = _tar({"b.tex": _tex("b"), "a.tex": _tex("a")})
        assert extract_tex(payload, "x").tex_text == _tex("a").decode()

    def test_archive_without_tex_is_rejected(self) -> None:
        payload = _tar({"readme.md": b"no tex here", "figure.png": bytes([137, 80, 78, 71])})
        with pytest.raises(EprintError, match=r"contains no .tex file"):
            extract_tex(payload, "x")

    @pytest.mark.parametrize(
        "hostile",
        [
            "/etc/passwd",
            "../../etc/passwd",
            "a/../../b.tex",
            BS * 2 + ".." + BS + ".." + BS + "etc",
        ],
    )
    def test_path_traversal_in_a_member_is_rejected(self, hostile: str) -> None:
        payload = _tar({hostile: PLAIN_TEX.encode()})
        with pytest.raises(EprintError, match="archive member"):
            extract_tex(payload, "x")

    def test_windows_absolute_member_is_rejected(self) -> None:
        payload = _tar({"C:" + BS + "win.tex": PLAIN_TEX.encode()})
        with pytest.raises(EprintError, match="absolute path"):
            extract_tex(payload, "x")

    def test_deterministic_choice_repeats_for_the_same_archive(self) -> None:
        payload = _tar({"z.tex": _tex("z"), "a.tex": _tex("a")})
        assert extract_tex(payload, "x") == extract_tex(payload, "x")
