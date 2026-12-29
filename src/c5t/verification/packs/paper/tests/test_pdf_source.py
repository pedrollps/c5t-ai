"""PDF tests: a valid file, the limits, and a render that is the same twice.

Every PDF here is built in ``tmp_path`` with PyMuPDF, so no binary fixture is
committed and no test reads the network. The limits are tested by *proving the
refusal happens before the work*: the page-count limit is checked on a document
whose page count is known, and the page-range check is checked on a one-page file
so ``0`` and ``2`` are the only wrong answers.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pytest

from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main
from c5t.verification.packs.paper.pdf import (
    MAX_PAGES,
    MAX_PDF_BYTES,
    PDF_MAGIC,
    PdfError,
    inspect_pdf,
    render_page,
)
from c5t.verification.packs.paper.sources import SourceStore

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _pdf(*, pages: int = 1, text: str = "E = 1", metadata: dict[str, str] | None = None) -> bytes:
    """Build a PDF in memory: ``pages`` pages, each with ``text`` on it."""
    document = pymupdf.open()
    for index in range(pages):
        page = document.new_page()
        page.insert_text((72, 72), f"{text} p{index + 1}")
    if metadata:
        document.set_metadata(metadata)
    try:
        return document.tobytes()
    finally:
        document.close()


def _encrypted(*, user_pw: str = "secret") -> bytes:
    """A PDF that needs a password to open."""
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "classified")
    try:
        return document.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw=user_pw,
            owner_pw=user_pw,
            permissions=0,
        )
    finally:
        document.close()


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class TestInspect:
    def test_a_valid_pdf_reports_its_hash_and_page_count(self) -> None:
        raw = _pdf(pages=3)
        inspected = inspect_pdf(raw)
        assert inspected.sha256 == _sha(raw)
        assert inspected.page_count == 3

    def test_the_hash_is_of_the_raw_bytes_not_a_re_encoding(self) -> None:
        raw = _pdf()
        assert inspect_pdf(raw).sha256 == _sha(raw)

    def test_an_empty_body_is_refused(self) -> None:
        with pytest.raises(PdfError, match="empty"):
            inspect_pdf(b"")

    def test_a_bad_magic_is_refused(self) -> None:
        with pytest.raises(PdfError, match="not a PDF"):
            inspect_pdf(b"<html>not a pdf</html>")

    def test_a_zip_pretending_to_be_a_pdf_is_refused(self) -> None:
        with pytest.raises(PdfError, match="not a PDF"):
            inspect_pdf(b"PK\x03\x04" + b"x" * 100)

    def test_a_body_over_the_byte_limit_is_refused(self) -> None:
        raw = _pdf()
        with pytest.raises(PdfError, match=r"over the .* limit"):
            inspect_pdf(raw, max_bytes=len(raw) - 1)

    def test_a_body_exactly_at_the_byte_limit_is_accepted(self) -> None:
        raw = _pdf()
        assert inspect_pdf(raw, max_bytes=len(raw)).page_count == 1

    def test_the_default_byte_limit_is_100_mb(self) -> None:
        assert MAX_PDF_BYTES == 100 * 1024 * 1024

    def test_the_default_page_limit_is_2000(self) -> None:
        assert MAX_PAGES == 2000

    def test_too_many_pages_is_refused(self) -> None:
        raw = _pdf(pages=3)
        with pytest.raises(PdfError, match=r"over the .*page limit"):
            inspect_pdf(raw, max_pages=2)

    def test_a_page_count_at_the_limit_is_accepted(self) -> None:
        raw = _pdf(pages=3)
        assert inspect_pdf(raw, max_pages=3).page_count == 3

    def test_an_encrypted_pdf_is_refused(self) -> None:
        with pytest.raises(PdfError, match="password"):
            inspect_pdf(_encrypted())

    def test_an_unreadable_pdf_is_refused_with_the_library_error_attached(self) -> None:
        with pytest.raises(PdfError, match="cannot read PDF"):
            inspect_pdf(PDF_MAGIC + b"garbage" * 10)

    def test_the_pdf_magic_is_four_bytes(self) -> None:
        assert PDF_MAGIC == b"%PDF-"


class TestRender:
    def test_the_render_is_a_nonempty_png(self) -> None:
        raw = _pdf()
        render = render_page(raw, 1)
        assert render.raw.startswith(PNG_MAGIC)
        assert len(render.raw) > 100
        assert render.sha256 == _sha(render.raw)
        assert render.page == 1

    def test_two_renders_of_the_same_page_are_byte_identical(self) -> None:
        raw = _pdf()
        assert render_page(raw, 1).raw == render_page(raw, 1).raw

    def test_two_separately_built_equal_documents_render_identically(self) -> None:
        assert render_page(_pdf(), 1).raw == render_page(_pdf(), 1).raw

    def test_a_different_page_renders_differently(self) -> None:
        raw = _pdf(pages=2)
        assert render_page(raw, 1).raw != render_page(raw, 2).raw

    @pytest.mark.parametrize("page", [0, -1, 2, 99])
    def test_an_out_of_range_page_is_refused(self, page: int) -> None:
        with pytest.raises(PdfError, match=r"outside 1\.\.1"):
            render_page(_pdf(), page)

    def test_page_zero_is_refused_on_a_multi_page_document(self) -> None:
        with pytest.raises(PdfError, match=r"outside 1\.\.3"):
            render_page(_pdf(pages=3), 0)

    def test_the_last_page_is_accepted(self) -> None:
        assert render_page(_pdf(pages=3), 3).page == 3

    def test_a_bool_is_not_a_page_number(self) -> None:
        with pytest.raises(PdfError, match="must be an int"):
            render_page(_pdf(), True)  # type: ignore[arg-type]

    def test_rendering_an_encrypted_pdf_is_refused(self) -> None:
        with pytest.raises(PdfError, match="password"):
            render_page(_encrypted(), 1)

    def test_the_render_is_opaque(self) -> None:
        """``alpha=False``: a viewer's background must not change the evidence."""
        render = render_page(_pdf(), 1)
        # A PNG with an alpha channel advertises colour type 6 or 4 in IHDR.
        assert render.raw[25] in (0, 2, 3)


class TestAddPdf:
    def test_add_stores_the_pdf_and_renders_the_page(self, tmp_path: Path) -> None:
        raw = _pdf(text="P = m v")
        source = tmp_path / "paper.pdf"
        source.write_bytes(raw)
        root = tmp_path / "corpus"

        code = main(
            ["add", "--root", str(root), "--id", "pdf:demo", "--pdf", str(source), "--page", "1"]
        )
        assert code == EXIT_OK

        paper = root / "papers" / "pdf_demo"
        assert (paper / "source.pdf").read_bytes() == raw
        assert (paper / "page-1.png").read_bytes().startswith(PNG_MAGIC)

        record = SourceStore(root).read()[0]
        assert record.kind == "local_pdf"
        assert record.pdf_sha256 == _sha(raw)
        assert record.png_sha256 == _sha((paper / "page-1.png").read_bytes())
        assert record.page_count == 1
        assert record.page == 1
        assert record.pdf_path == "papers/pdf_demo/source.pdf"
        assert record.png_path == "papers/pdf_demo/page-1.png"

    def test_the_hash_matches_the_raw_bytes(self, tmp_path: Path) -> None:
        raw = _pdf()
        source = tmp_path / "paper.pdf"
        source.write_bytes(raw)
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
        assert SourceStore(root).read()[0].pdf_sha256 == _sha(raw)

    def test_the_title_falls_back_to_the_pdf_metadata(self, tmp_path: Path) -> None:
        raw = _pdf(metadata={"title": "A Metadata Title"})
        source = tmp_path / "paper.pdf"
        source.write_bytes(raw)
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
        assert SourceStore(root).read()[0].title == "A Metadata Title"

    def test_an_explicit_title_wins(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf(metadata={"title": "Metadata"}))
        root = tmp_path / "corpus"
        main(
            [
                "add",
                "--root",
                str(root),
                "--id",
                "pdf:1",
                "--pdf",
                str(source),
                "--page",
                "1",
                "--title",
                "Chosen",
            ]
        )
        assert SourceStore(root).read()[0].title == "Chosen"

    def test_a_missing_pdf_is_an_error_and_writes_nothing(self, tmp_path: Path) -> None:
        root = tmp_path / "corpus"
        code = main(
            [
                "add",
                "--root",
                str(root),
                "--id",
                "pdf:1",
                "--pdf",
                str(tmp_path / "nope.pdf"),
                "--page",
                "1",
            ]
        )
        assert code == EXIT_ERROR
        assert not (root / "sources.toml").exists()

    def test_page_zero_is_an_error_and_writes_nothing(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        root = tmp_path / "corpus"
        code = main(
            ["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "0"]
        )
        assert code == EXIT_ERROR
        assert not (root / "sources.toml").exists()
        assert not (root / "papers").exists()

    def test_an_out_of_range_page_is_an_error_and_writes_nothing(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf(pages=2))
        root = tmp_path / "corpus"
        code = main(
            ["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "3"]
        )
        assert code == EXIT_ERROR
        assert not (root / "sources.toml").exists()

    def test_an_encrypted_pdf_is_an_error(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_encrypted())
        root = tmp_path / "corpus"
        assert (
            main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
            == EXIT_ERROR
        )
        assert not (root / "sources.toml").exists()

    def test_a_non_pdf_is_an_error(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(b"not a pdf at all")
        root = tmp_path / "corpus"
        assert (
            main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
            == EXIT_ERROR
        )

    def test_a_duplicate_id_is_an_error_and_changes_nothing(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        root = tmp_path / "corpus"
        argv = ["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"]
        assert main(argv) == EXIT_OK
        before = (root / "sources.toml").read_bytes()
        assert main(argv) == EXIT_ERROR
        assert (root / "sources.toml").read_bytes() == before

    def test_pdf_without_page_is_an_error(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        assert (
            main(["add", "--root", str(tmp_path / "c"), "--id", "pdf:1", "--pdf", str(source)])
            == EXIT_ERROR
        )

    def test_page_without_pdf_is_an_error(self, tmp_path: Path) -> None:
        tex = tmp_path / "paper.tex"
        tex.write_text(chr(92) + "documentclass{article}", encoding="utf-8")
        assert (
            main(
                [
                    "add",
                    "--root",
                    str(tmp_path / "c"),
                    "--id",
                    "pdf:1",
                    "--tex",
                    str(tex),
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )

    def test_pdf_together_with_tex_is_an_error(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        tex = tmp_path / "paper.tex"
        tex.write_text("x", encoding="utf-8")
        assert (
            main(
                [
                    "add",
                    "--root",
                    str(tmp_path / "c"),
                    "--id",
                    "pdf:1",
                    "--pdf",
                    str(source),
                    "--tex",
                    str(tex),
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )

    def test_two_runs_of_the_same_input_produce_the_same_digests(self, tmp_path: Path) -> None:
        raw = _pdf()
        source = tmp_path / "paper.pdf"
        source.write_bytes(raw)
        digests = []
        for index in range(2):
            root = tmp_path / f"corpus{index}"
            main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
            record = SourceStore(root).read()[0]
            digests.append((record.pdf_sha256, record.png_sha256))
        assert digests[0] == digests[1]

    def test_the_ledger_block_has_the_pdf_fields_and_no_tex_fields(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
        ledger = (root / "sources.toml").read_text(encoding="utf-8")
        assert 'kind = "local_pdf"' in ledger
        assert "page_count = 1" in ledger
        assert 'pdf_sha256 = "' in ledger
        assert 'png_sha256 = "' in ledger
        assert "tex_sha256" not in ledger
        assert "tex_path" not in ledger

    def test_a_second_page_of_the_same_pdf_gets_its_own_render_name(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf(pages=2))
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "2"])
        assert (root / "papers" / "pdf_1" / "page-2.png").is_file()
        assert not (root / "papers" / "pdf_1" / "page-1.png").exists()

    def test_a_tex_source_still_works_alongside_a_pdf_source(self, tmp_path: Path) -> None:
        tex = tmp_path / "paper.tex"
        tex.write_text(chr(92) + "documentclass{article}", encoding="utf-8")
        pdf = tmp_path / "paper.pdf"
        pdf.write_bytes(_pdf())
        root = tmp_path / "corpus"
        assert main(["add", "--root", str(root), "--id", "tex:1", "--tex", str(tex)]) == EXIT_OK
        assert (
            main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(pdf), "--page", "1"])
            == EXIT_OK
        )
        records = SourceStore(root).read()
        assert [record.kind for record in records] == ["local_tex", "local_pdf"]
