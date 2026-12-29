"""Digest tests: the provenance hash describes the bytes, not the decoded text.

This is the distinction the review caught. ``tex_text`` is normalised — CRLF and
lone CR become LF — because that is the shape a reviewer and the label scanner
want. But the digest answers "which artifact did we ingest?", and two artifacts
that differ only in line endings are two artifacts. So the hash is taken over the
raw bytes and a CRLF file and an LF file must not collide.
"""

from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

from c5t.verification.packs.paper.cli import EXIT_OK, main
from c5t.verification.packs.paper.eprint import extract_tex
from c5t.verification.packs.paper.sources import SourceStore

BS = chr(92)

LINE = BS + "documentclass{article}"
CRLF_TEX = (
    LINE + "\r\n" + BS + "begin{document}" + "\r\n" + BS + "end{document}" + "\r\n"
).encode()
LF_TEX = CRLF_TEX.replace(b"\r\n", b"\n")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _tar(payload: bytes, name: str = "main.tex") -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo(name=name)
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


class _Response(io.BytesIO):
    def __init__(self, payload: bytes, url: str = "https://arxiv.org/e-print/2404.03647") -> None:
        super().__init__(payload)
        self._url = url

    def geturl(self) -> str:
        return self._url


class TestCrlfIsNotTheSameArtifact:
    def test_the_two_bodies_really_differ(self) -> None:
        assert CRLF_TEX != LF_TEX
        assert _sha(CRLF_TEX) != _sha(LF_TEX)

    def test_decoded_text_is_equal_after_normalisation(self) -> None:
        # The normalisation still happens — for text, which is what it is for.
        assert extract_tex(CRLF_TEX, "x").tex_text == extract_tex(LF_TEX, "x").tex_text

    def test_raw_bytes_survive_extraction_unchanged(self) -> None:
        fetched = extract_tex(CRLF_TEX, "x")
        assert fetched.raw_tex_bytes == CRLF_TEX
        assert fetched.raw_tex_bytes.count(b"\r\n") == 3


class TestRawBytesHashOfPlainBody:
    def test_the_fetched_bytes_are_the_body_untouched(self) -> None:
        fetched = extract_tex(LF_TEX, "x")
        assert fetched.raw_tex_bytes == LF_TEX

    def test_a_crlf_body_and_an_lf_body_hash_differently(self) -> None:
        crlf = extract_tex(CRLF_TEX, "x")
        lf = extract_tex(LF_TEX, "x")
        assert _sha(crlf.raw_tex_bytes) != _sha(lf.raw_tex_bytes)
        assert _sha(crlf.raw_tex_bytes) == _sha(CRLF_TEX)
        assert _sha(lf.raw_tex_bytes) == _sha(LF_TEX)


class TestRawBytesHashOfArchiveMember:
    def test_the_member_bytes_are_the_ones_inside_the_tar(self) -> None:
        fetched = extract_tex(_tar(CRLF_TEX), "x")
        assert fetched.raw_tex_bytes == CRLF_TEX

    def test_crlf_inside_a_tar_hashes_differently_from_lf(self) -> None:
        crlf = extract_tex(_tar(CRLF_TEX), "x")
        lf = extract_tex(_tar(LF_TEX), "x")
        assert _sha(crlf.raw_tex_bytes) == _sha(CRLF_TEX)
        assert _sha(lf.raw_tex_bytes) == _sha(LF_TEX)
        assert _sha(crlf.raw_tex_bytes) != _sha(lf.raw_tex_bytes)

    def test_the_stored_text_is_still_normalised(self) -> None:
        fetched = extract_tex(_tar(CRLF_TEX), "x")
        assert "\r" not in fetched.tex_text


class TestCliHashesRawBytes:
    def test_tex_path_is_hashed_as_read_from_disk(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.tex"
        source.write_bytes(CRLF_TEX)
        root = tmp_path / "corpus"
        assert (
            main(["add", "--root", str(root), "--id", "arxiv:1", "--tex", str(source)]) == EXIT_OK
        )

        record = SourceStore(root).read()[0]
        assert record.tex_sha256 == _sha(CRLF_TEX)
        assert record.tex_sha256 != _sha(LF_TEX)
        assert record.tex_sha256 != _sha(LF_TEX.decode("utf-8").encode("utf-8"))

    def test_two_files_differing_only_in_line_endings_get_two_digests(self, tmp_path: Path) -> None:
        crlf = tmp_path / "crlf.tex"
        lf = tmp_path / "lf.tex"
        crlf.write_bytes(CRLF_TEX)
        lf.write_bytes(LF_TEX)
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "a:1", "--tex", str(crlf)])
        main(["add", "--root", str(root), "--id", "a:2", "--tex", str(lf)])
        digests = [record.tex_sha256 for record in SourceStore(root).read()]
        assert len(set(digests)) == 2

    def test_arxiv_add_hashes_the_plain_body_not_the_decoded_text(self, tmp_path: Path) -> None:
        root = tmp_path / "corpus"
        code = main(
            ["add", "--root", str(root), "--id", "arxiv:2404.03647", "--arxiv", "2404.03647"],
            opener=lambda url, *, timeout: _Response(CRLF_TEX),
        )
        assert code == EXIT_OK
        assert SourceStore(root).read()[0].tex_sha256 == _sha(CRLF_TEX)

    def test_arxiv_add_hashes_the_tar_body_not_the_member(self, tmp_path: Path) -> None:
        """The e-print *as received* is the tar; that is the artifact to digest.

        The member's bytes are recoverable from it, so hashing the tar is the
        stronger statement: it identifies the exact download.
        """
        payload = _tar(CRLF_TEX)
        root = tmp_path / "corpus"
        code = main(
            ["add", "--root", str(root), "--id", "arxiv:2404.03647", "--arxiv", "2404.03647"],
            opener=lambda url, *, timeout: _Response(payload),
        )
        assert code == EXIT_OK
        record = SourceStore(root).read()[0]
        assert record.tex_sha256 == _sha(payload)
        assert record.tex_sha256 != _sha(CRLF_TEX)

    def test_the_stored_file_is_still_the_normalised_text(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.tex"
        source.write_bytes(CRLF_TEX)
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "arxiv:1", "--tex", str(source)])
        stored = root / "papers" / "arxiv_1" / "main.tex"
        assert b"\r\n" not in stored.read_bytes()
