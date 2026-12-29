"""A PDF over ``pdf.WHOLE_MAX_PAGES`` pages is stored as the cited page alone (the owner, 14/12).

"Livro pode ser páginas, mas Papers podem ser PDF inteiros ... máximo de 80 paginas";
"vale pra tudo": ``add --pdf`` and the provenance-verified ingest both follow it.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty
from test_provenance import env  # noqa: F401  (the fixture, reused)

from c5t.verification.packs.paper import pdf, verify, view
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main
from c5t.verification.packs.paper.provenance import ingest_verified_pdf
from c5t.verification.packs.paper.sources import (
    SourceRecord,
    SourceStore,
    SourceStoreError,
    sha256_bytes,
)

LATEX = r"T = 2 \pi \sqrt{\frac{L}{g}}"
CITED = 57
BBOX = "40,40,400,120"


def _book(pages: int, cited: int = CITED) -> bytes:
    document = pymupdf.open()
    for number in range(1, pages + 1):
        text = "T = 2 pi sqrt(L/g)" if number == cited else f"page {number}"
        document.new_page().insert_text((72, 72), text)
    try:
        return document.tobytes()
    finally:
        document.close()


def _pages(raw: bytes) -> list[str]:
    with pymupdf.open(stream=raw, filetype="pdf") as document:
        return [page.get_text().strip() for page in document]


class TestKeptPdf:
    def test_a_paper_is_kept_whole(self) -> None:
        raw = _book(pdf.WHOLE_MAX_PAGES)
        assert pdf.kept_pdf(raw, CITED) == (raw, CITED)

    def test_a_book_keeps_the_cited_page_alone(self) -> None:
        kept, page = pdf.kept_pdf(_book(pdf.WHOLE_MAX_PAGES + 1), CITED)
        assert page == 1
        assert _pages(kept) == ["T = 2 pi sqrt(L/g)"]

    @pytest.mark.parametrize("page", [0, 82, True, "1"])
    def test_a_page_outside_the_pdf_is_refused(self, page: object) -> None:
        with pytest.raises(pdf.PdfError, match=r"outside 1\.\.81"):
            pdf.kept_pdf(_book(81), page)  # type: ignore[arg-type]


class TestAdd:
    def test_a_book_stores_one_page_and_records_the_whole(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        book, root = tmp_path / "book.pdf", tmp_path / "corpus"
        raw = _book(120)
        book.write_bytes(raw)
        ids = ["--root", str(root), "--id", "pdf:book"]
        assert main(["add", *ids, "--pdf", str(book), "--page", str(CITED)]) == EXIT_OK
        (record,) = SourceStore(root).read()
        stored = (root / str(record.pdf_path)).read_bytes()
        assert _pages(stored) == ["T = 2 pi sqrt(L/g)"]
        assert (record.page, record.page_count, record.stored_page) == (CITED, 120, 1)
        assert record.pdf_sha256 == sha256_bytes(stored)
        assert record.cut_from_sha256 == sha256_bytes(raw)
        assert record.png_path.endswith(f"page-{CITED}.png")
        out = capsys.readouterr().out
        assert f"stored:  page {CITED} alone" in out and sha256_bytes(raw) in out

    def test_a_paper_is_stored_whole(self, tmp_path: Path) -> None:
        paper, root = tmp_path / "paper.pdf", tmp_path / "corpus"
        paper.write_bytes(_book(80))
        ids = ["--root", str(root), "--id", "pdf:paper"]
        assert main(["add", *ids, "--pdf", str(paper), "--page", str(CITED)]) == EXIT_OK
        (record,) = SourceStore(root).read()
        assert (root / str(record.pdf_path)).read_bytes() == paper.read_bytes()
        assert record.cut_from_sha256 is None and record.stored_page == CITED
        assert "cut_from_sha256" not in (root / "sources.toml").read_text("utf-8")

    def test_a_page_past_the_end_adds_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        book, root = tmp_path / "book.pdf", tmp_path / "corpus"
        book.write_bytes(_book(90))
        ids = ["--root", str(root), "--id", "pdf:book"]
        assert main(["add", *ids, "--pdf", str(book), "--page", "91"]) == EXIT_ERROR
        assert "outside 1..90" in capsys.readouterr().err
        assert not (root / "papers").exists()

    def test_provenance_ingest_cuts_a_book_too(self, env: dict) -> None:  # noqa: F811
        raw = _book(81)
        (env["allowed_root"] / "p.pdf").write_bytes(raw)
        record = ingest_verified_pdf(**{**env, "expected_sha256": sha256_bytes(raw)}, page=CITED)
        stored = (env["root"] / str(record.pdf_path)).read_bytes()
        assert _pages(stored) == ["T = 2 pi sqrt(L/g)"]
        assert record.cut_from_sha256 == sha256_bytes(raw)
        assert SourceStore(env["root"]).read() == [record]


class TestLedger:
    def _record(self, **extra: object) -> SourceRecord:
        fields: dict[str, object] = {
            "id": "pdf:x",
            "kind": "local_pdf",
            "title": "x",
            "added_at": "2026-12-14T00:00:00Z",
            "page_count": 2,
            "page": 2,
            "pdf_sha256": "a" * 64,
            "png_sha256": "b" * 64,
            "pdf_path": "papers/pdf_x/source.pdf",
            "png_path": "papers/pdf_x/page-2.png",
        }
        return SourceRecord(**{**fields, **extra})  # type: ignore[arg-type]

    def test_the_field_must_be_a_digest(self) -> None:
        with pytest.raises(SourceStoreError, match="cut_from_sha256"):
            self._record(cut_from_sha256="nope")

    def test_only_a_pdf_source_can_be_cut(self) -> None:
        with pytest.raises(SourceStoreError, match="only a local_pdf"):
            SourceRecord(
                id="tex:x",
                kind="local_tex",
                title="x",
                added_at="2026-12-14T00:00:00Z",
                tex_sha256="c" * 64,
                tex_path="papers/tex_x/source.tex",
                cut_from_sha256="d" * 64,
            )

    def test_it_round_trips_through_the_toml_block(self, tmp_path: Path) -> None:
        record = self._record(cut_from_sha256="d" * 64)
        assert record.to_dict()["cut_from_sha256"] == "d" * 64
        SourceStore(tmp_path).append(record)
        assert "cut_from_sha256" in (tmp_path / "sources.toml").read_text("utf-8")
        assert SourceStore(tmp_path).read() == [record]


class TestLocked:
    """The whole chain on a cut book: crop, approve, every verifier check, view, export."""

    def test_a_cropped_equation_from_a_book_locks_and_verifies(self, tmp_path: Path) -> None:
        book, root = tmp_path / "book.pdf", tmp_path / "corpus"
        book.write_bytes(_book(200))
        ids = ["--root", str(root), "--id", "pdf:book"]
        page = ["--page", str(CITED)]
        assert main(["add", *ids, "--pdf", str(book), *page]) == EXIT_OK
        (root / "papers" / "pdf_book" / "symbols.toml").write_text(
            "\n".join(
                f'[[symbol]]\nname = "{n}"\nunit = "{u}"\ndescription = "d"\n'
                f'ident = "{n}"\ndomain = [0.1, 10]\nassumptions = ["positive"]\n'
                for n, u in (("T", "s"), ("L", "m"), ("g", "m/s^2"))
            ),
            encoding="utf-8",
        )
        eq = [*ids, "--label", "eq:period"]
        assert main(["equation", *eq, "--latex", LATEX, *page, "--bbox", BBOX]) == EXIT_OK
        (source,) = SourceStore(root).read()
        stored = (root / str(source.pdf_path)).read_bytes()
        bbox = tuple(float(v) for v in BBOX.split(","))
        crop = pdf.render_region(stored, 1, bbox=bbox).sha256
        stdin = confirming_tty(LATEX, crop_sha256=crop)
        assert main(["approve", *eq, "--approver", "Owner"], stdin=stdin) == EXIT_OK

        (equation,) = SourceStore(root).read_equations()
        assert equation.page == CITED and equation.crop_sha256 == crop
        verdicts = verify.verify_equation(root, equation)
        assert {v.check for v in verdicts} >= {"pdf", "crop"}
        assert [v for v in verdicts if v.status != verify.PASS] == []
        assert main(["verify-receipt", *eq]) == EXIT_OK
        picture, caption = view.paper_image(root, equation)
        assert picture.startswith(b"\x89PNG") and caption == f"paper: page {CITED} (crop)"
        assert main(["export-spec", *eq, "--out", str(tmp_path / "spec.json")]) == EXIT_OK
