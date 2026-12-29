"""v0.2b region crop: bbox refusals, determinism, and binding to the ledger.

The binding tests prove ``verify-receipt`` re-renders the crop from the PDF: the
strongest tamper rewrites the crop digest in the ledger *and* the receipt (and
the receipt digest), so every stored value agrees and only the re-render can
disagree. No network, no monkeypatch.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty, resign
from test_determinism import _run_isolated

from c5t.verification.packs.paper import pdf
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK, main
from c5t.verification.packs.paper.sources import (
    EquationRecord,
    SourceStore,
    SourceStoreError,
    sha256_bytes,
)

POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"
SYMBOLS_TOML = (
    '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "power"\n\n'
    '[[symbol]]\nname = "rho"\nunit = "kg/m^3"\ndescription = "density"\n\n'
    '[[symbol]]\nname = "A"\nunit = "m^2"\ndescription = "area"\n\n'
    '[[symbol]]\nname = "v"\nunit = "m/s"\ndescription = "speed"\n'
)
BBOX = "50,50,300,100"


def _pdf(width: float = 200, height: float = 100, *, rotate: int = 0) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=width, height=height)
    page.insert_text((20, 40), "P = 1/2 rho A v^3")
    if rotate:
        page.set_rotation(rotate)
    try:
        return document.tobytes()
    finally:
        document.close()


RAW = _pdf()


def _cropbox_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    page.insert_text((120, 90), "P = 1/2 rho A v^3")
    page.set_cropbox(pymupdf.Rect(100, 50, 300, 200))
    try:
        return document.tobytes()
    finally:
        document.close()


class TestBboxRefusals:
    @pytest.mark.parametrize(
        ("bbox", "match"),
        [
            ((True, 0, 10, 10), "must be a number"),
            ((0, 0, "10", 10), "must be a number"),
            ((0, 0, math.nan, 10), "finite"),
            ((0, 0, math.inf, 10), "finite"),
            ((10, 0, 5, 10), "inverted"),
            ((0, 10, 10, 5), "inverted"),
            ((5, 0, 5, 10), "empty"),
            ((0, 5, 10, 5), "empty"),
            ((-1, 0, 10, 10), "negative"),
            ((0, 0, 10), "four numbers"),
            ("0,0,10,10", "four numbers"),
            ((0, 0, 200.001, 100), "leaves page"),
            ((0, 0, 200, 100.5), "leaves page"),
        ],
    )
    def test_a_bad_bbox_is_refused_not_clamped(self, bbox: object, match: str) -> None:
        with pytest.raises(pdf.PdfError, match=match):
            pdf.render_region(RAW, 1, bbox=bbox)

    @pytest.mark.parametrize("page", [0, 2, True])
    def test_a_bad_page_is_refused(self, page: object) -> None:
        with pytest.raises(pdf.PdfError, match="page"):
            pdf.render_region(RAW, page, bbox=(0, 0, 10, 10))  # type: ignore[arg-type]

    @pytest.mark.parametrize("scale", [0, -1, math.nan, True, pdf.MAX_CROP_SCALE + 1])
    def test_a_bad_scale_is_refused(self, scale: object) -> None:
        with pytest.raises(pdf.PdfError, match="scale"):
            pdf.render_region(RAW, 1, bbox=(0, 0, 10, 10), scale=scale)

    def test_a_crop_over_the_pixel_limit_is_refused(self) -> None:
        with pytest.raises(pdf.PdfError, match="pixel limit"):
            pdf.render_region(RAW, 1, bbox=(0, 0, 100, 100), max_pixels=100)

    def test_a_subpixel_crop_still_renders_one_pixel(self) -> None:
        crop = pdf.render_region(RAW, 1, bbox=(10.1, 10.1, 10.2, 10.2), scale=1)
        assert pymupdf.Pixmap(crop.raw).width >= 1

    def test_a_rotated_page_is_refused(self) -> None:
        with pytest.raises(pdf.PdfError, match="rotated"):
            pdf.render_region(_pdf(rotate=90), 1, bbox=(0, 0, 10, 10))

    def test_bbox_is_normalized_to_the_cropbox_not_the_mediabox(self) -> None:
        # The CropBox is offset inside a 400x300 MediaBox; page.rect is its
        # normalized 200x150 view. A bbox in displayed-page points therefore
        # renders, and the MediaBox width is not the limit.
        crop = pdf.render_region(_cropbox_pdf(), 1, bbox=(0, 0, 10, 10), scale=2)
        assert crop.raw.startswith(b"\x89PNG")
        with pytest.raises(pdf.PdfError, match="leaves page"):
            pdf.render_region(_cropbox_pdf(), 1, bbox=(0, 0, 201, 10))


class TestRender:
    def test_the_exact_page_boundary_renders(self) -> None:
        crop = pdf.render_region(RAW, 1, bbox=(0, 0, 200, 100), scale=2)
        assert crop.raw.startswith(b"\x89PNG")
        assert crop.raw == pdf.render_page(RAW, 1).raw  # whole page == 2x page render

    def test_the_record_carries_the_evidence(self) -> None:
        crop = pdf.render_region(RAW, 1, bbox=[10, 20, 110, 70], scale=3)
        record = crop.to_dict()
        assert record == {
            "renderer": "pypdfium2",
            "renderer_version": crop.renderer_version,
            "doc_sha256": sha256_bytes(RAW),
            "page": 1,
            "bbox": [10.0, 20.0, 110.0, 70.0],
            "scale": 3.0,
            "crop_sha256": sha256_bytes(crop.raw),
            "crop_png_bytes": len(crop.raw),
        }
        assert "pdfium" in crop.renderer_version
        pixmap = pymupdf.Pixmap(crop.raw)
        assert (pixmap.width, pixmap.height) == (300, 150)

    def test_the_same_crop_is_the_same_png_under_two_hash_seeds(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(RAW)
        code = (
            "import sys, pathlib; from c5t.verification.packs.paper import pdf; "
            "print(pdf.render_region(pathlib.Path(sys.argv[1]).read_bytes(), 1, "
            "bbox=(10, 20, 110, 70), scale=3).sha256)"
        )
        first = _run_isolated(code, "0", str(source))
        second = _run_isolated(code, "1", str(source))
        assert re.fullmatch(r"[0-9a-f]{64}", first)
        expected = pdf.render_region(RAW, 1, bbox=(10, 20, 110, 70), scale=3).sha256
        assert first == second == expected


class TestCropCommand:
    def test_crop_prints_the_record_and_writes_the_png(self, tmp_path: Path, capsys) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(RAW)
        out = tmp_path / "crop.png"
        args = ["crop", "--pdf", str(source), "--page", "1", "--bbox", "0,0,100,50"]
        assert main([*args, "--out", str(out)]) == EXIT_OK
        record = json.loads(capsys.readouterr().out)
        assert record["crop_sha256"] == sha256_bytes(out.read_bytes())
        assert record["bbox"] == [0.0, 0.0, 100.0, 50.0]

    @pytest.mark.parametrize("bbox", ["0,0,100", "a,b,c,d", "0,0,nan,10", "0,0,201,10"])
    def test_crop_refuses_a_bad_bbox_with_exit_2(self, tmp_path: Path, bbox: str) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(RAW)
        assert main(["crop", "--pdf", str(source), "--page", "1", "--bbox", bbox]) == EXIT_ERROR

    def test_crop_of_a_missing_file_is_exit_2(self, tmp_path: Path) -> None:
        missing = str(tmp_path / "nope.pdf")
        assert main(["crop", "--pdf", missing, "--page", "1", "--bbox", "0,0,1,1"]) == EXIT_ERROR


# ---- ledger binding ---------------------------------------------------------


def _corpus(tmp_path: Path, bbox: str | None, *, approve: bool = True) -> Path:
    root = tmp_path / "corpus"
    source = tmp_path / "paper.pdf"
    source.write_bytes(_pdf(595, 842))
    base = ["--root", str(root), "--id", "pdf:betz"]
    assert main(["add", *base, "--pdf", str(source), "--page", "1"]) == EXIT_OK
    (root / "papers" / "pdf_betz" / "symbols.toml").write_text(SYMBOLS_TOML, encoding="utf-8")
    crop_arg = [] if bbox is None else ["--bbox", bbox]
    equation = ["equation", *base, "--label", "eq:power", "--latex", POWER_TEX, "--page", "1"]
    assert main([*equation, *crop_arg]) == EXIT_OK
    if not approve:
        return root
    crop_sha = None
    if bbox is not None:
        crop_sha = pdf.render_region(
            (root / "papers" / "pdf_betz" / "source.pdf").read_bytes(),
            1,
            bbox=(50, 50, 300, 100),
        ).sha256
    approve_args = ["approve", *base, "--label", "eq:power", "--approver", "Owner"]
    assert main(approve_args, stdin=confirming_tty(POWER_TEX, crop_sha256=crop_sha)) == EXIT_OK
    return root


def _verify(root: Path) -> int:
    return main(["verify-receipt", "--root", str(root), "--id", "pdf:betz", "--label", "eq:power"])


def _receipt(root: Path) -> Path:
    return root / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"


def _rewrite(root: Path, ledger_old: str, ledger_new: str, receipt_edit: dict) -> None:
    """Edit the ledger and receipt consistently, so only a re-render can object."""
    receipt = _receipt(root)
    payload = resign(json.loads(receipt.read_text(encoding="utf-8")) | receipt_edit)
    receipt.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    ledger = root / "sources.toml"
    text = ledger.read_text(encoding="utf-8")
    assert ledger_old in text
    old_digest = re.search(r'receipt_sha256 = "([0-9a-f]{64})"', text).group(1)  # type: ignore[union-attr]
    text = text.replace(ledger_old, ledger_new).replace(
        old_digest, sha256_bytes(receipt.read_bytes())
    )
    ledger.write_text(text, encoding="utf-8")
    SourceStore(root)._write_manifest()


class TestApproveShowsTheCrop:
    def test_approve_writes_a_viewable_png_and_requires_the_crop_prefix(
        self, tmp_path: Path, capsys
    ) -> None:
        root = _corpus(tmp_path, BBOX, approve=False)
        approve = [
            "approve",
            "--root",
            str(root),
            "--id",
            "pdf:betz",
            "--label",
            "eq:power",
            "--approver",
            "Owner",
        ]
        # Canonical prefix alone is not enough once a crop is attached.
        assert main(approve, stdin=confirming_tty(POWER_TEX)) == EXIT_ERROR
        assert not _receipt(root).exists()
        expected = pdf.render_region(
            (root / "papers" / "pdf_betz" / "source.pdf").read_bytes(),
            1,
            bbox=(50, 50, 300, 100),
        )
        previews = list((root / ".pending").glob("*.crop.png"))
        assert len(previews) == 1
        assert sha256_bytes(previews[0].read_bytes()) == expected.sha256
        assert str(previews[0]) in capsys.readouterr().out
        # Correct canonical + crop prefix approves.
        assert (
            main(approve, stdin=confirming_tty(POWER_TEX, crop_sha256=expected.sha256)) == EXIT_OK
        )
        assert _receipt(root).exists()


class TestLedgerBinding:
    def test_an_approved_crop_is_in_the_ledger_and_receipt_and_verifies(
        self, tmp_path: Path, capsys
    ) -> None:
        root = _corpus(tmp_path, BBOX)
        (record,) = SourceStore(root).read_equations()
        expected = pdf.render_region(
            (root / "papers" / "pdf_betz" / "source.pdf").read_bytes(),
            1,
            bbox=(50, 50, 300, 100),
        )
        assert record.crop_bbox == (50.0, 50.0, 300.0, 100.0)
        assert record.crop_scale == 2.0
        assert record.crop_sha256 == expected.sha256
        receipt = json.loads(_receipt(root).read_text(encoding="utf-8"))
        assert receipt["crop_sha256"] == expected.sha256
        assert receipt["crop_bbox"] == [50.0, 50.0, 300.0, 100.0]
        capsys.readouterr()
        assert _verify(root) == EXIT_OK
        assert "PASS crop" in capsys.readouterr().out

    def test_a_legacy_entry_without_a_crop_still_verifies(self, tmp_path: Path, capsys) -> None:
        root = _corpus(tmp_path, None)
        assert "crop" not in (root / "sources.toml").read_text(encoding="utf-8")
        (record,) = SourceStore(root).read_equations()
        assert record.crop_bbox is None
        assert "crop" not in record.to_dict()
        capsys.readouterr()
        assert _verify(root) == EXIT_OK
        assert "crop" not in capsys.readouterr().out

    def test_a_tampered_crop_hash_fails_even_when_every_record_agrees(
        self, tmp_path: Path, capsys
    ) -> None:
        root = _corpus(tmp_path, BBOX)
        (record,) = SourceStore(root).read_equations()
        forged = "0" * 64
        _rewrite(root, record.crop_sha256, forged, {"crop_sha256": forged})
        capsys.readouterr()
        assert _verify(root) == EXIT_FAIL
        out = capsys.readouterr().out
        assert "FAIL crop: re-rendered crop hashes to" in out
        assert "PASS receipt-fields" in out

    def test_a_moved_bbox_fails_on_the_re_render(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path, BBOX)
        _rewrite(
            root,
            "crop_bbox = [50.0, 50.0, 300.0, 100.0]",
            "crop_bbox = [50.0, 50.0, 300.0, 120.0]",
            {"crop_bbox": [50.0, 50.0, 300.0, 120.0]},
        )
        assert _verify(root) == EXIT_FAIL

    def test_a_crop_stripped_from_the_ledger_disagrees_with_the_receipt(
        self, tmp_path: Path, capsys
    ) -> None:
        root = _corpus(tmp_path, BBOX)
        ledger = root / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(re.sub(r"crop_[a-z0-9]+ = .*\n", "", text), encoding="utf-8")
        SourceStore(root)._write_manifest()
        capsys.readouterr()
        assert _verify(root) == EXIT_FAIL
        assert "crop_bbox" in capsys.readouterr().out

    def test_a_renderer_drift_with_a_mismatch_is_indeterminate(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path, BBOX)
        (record,) = SourceStore(root).read_equations()
        receipt = json.loads(_receipt(root).read_text(encoding="utf-8"))
        tools = receipt["tool_versions"] | {"pypdfium2": "0.0.1"}
        forged = "0" * 64
        _rewrite(root, record.crop_sha256, forged, {"crop_sha256": forged, "tool_versions": tools})
        assert _verify(root) == 3  # INDETERMINATE: drift cannot be told from tampering

    def test_a_missing_pdf_fails_the_crop(self, tmp_path: Path, capsys) -> None:
        root = _corpus(tmp_path, BBOX)
        (root / "papers" / "pdf_betz" / "source.pdf").unlink()
        capsys.readouterr()
        assert _verify(root) == EXIT_FAIL
        assert "FAIL crop" in capsys.readouterr().out

    def test_an_out_of_page_bbox_is_refused_at_equation(self, tmp_path: Path) -> None:
        with pytest.raises(AssertionError):
            _corpus(tmp_path, "0,0,600,10")

    def test_a_pending_crop_edited_to_garbage_is_refused_at_approve(self, tmp_path: Path) -> None:
        root = tmp_path / "corpus"
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf(595, 842))
        base = ["--root", str(root), "--id", "pdf:betz"]
        assert main(["add", *base, "--pdf", str(source), "--page", "1"]) == EXIT_OK
        (root / "papers" / "pdf_betz" / "symbols.toml").write_text(SYMBOLS_TOML, encoding="utf-8")
        equation = ["equation", *base, "--label", "eq:power", "--latex", POWER_TEX, "--page", "1"]
        assert main([*equation, "--bbox", BBOX]) == EXIT_OK
        pending = root / "papers" / "pdf_betz" / "pending" / "eq_power.json"
        payload = json.loads(pending.read_text(encoding="utf-8"))
        payload["crop"] = {"bbox": [0, 0, 9999, 10], "scale": 2}
        pending.write_text(json.dumps(payload), encoding="utf-8")
        approve = ["approve", *base, "--label", "eq:power", "--approver", "Owner"]
        assert main(approve, stdin=confirming_tty(POWER_TEX)) == EXIT_ERROR
        payload["crop"] = "oops"
        pending.write_text(json.dumps(payload), encoding="utf-8")
        assert main(approve, stdin=confirming_tty(POWER_TEX)) == EXIT_ERROR
        assert not SourceStore(root).read_equations()


class TestRecordShape:
    def _kwargs(self, **crop: object) -> dict[str, object]:
        digest = "a" * 64
        return {
            "id": "s#l",
            "source": "s",
            "label": "l",
            "latex": "x",
            "sympy_srepr": "x",
            "sympy_latex": "x",
            "page": 1,
            "symbols": (("x", "m"),),
            "symbols_path": "p",
            "symbols_sha256": digest,
            "pdf_sha256": digest,
            "png_sha256": digest,
            "approved_by": "A",
            "approved_at": "t",
            "receipt_path": "r",
            "receipt_sha256": digest,
            **crop,
        }

    def test_a_partial_crop_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="crop needs"):
            EquationRecord(**self._kwargs(crop_bbox=(0, 0, 1, 1)))  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "crop",
        [
            {"crop_bbox": (1, 0, 0, 1), "crop_scale": 2, "crop_sha256": "a" * 64},
            {"crop_bbox": (0, 0, 1, 1), "crop_scale": 0, "crop_sha256": "a" * 64},
            {"crop_bbox": (0, 0, 1, 1), "crop_scale": 2, "crop_sha256": "nope"},
        ],
    )
    def test_a_bad_crop_is_refused(self, crop: dict[str, object]) -> None:
        with pytest.raises(SourceStoreError):
            EquationRecord(**self._kwargs(**crop))  # type: ignore[arg-type]
