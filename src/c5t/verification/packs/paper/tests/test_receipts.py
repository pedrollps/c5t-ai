"""Receipt tests: what was approved, that it cannot be rewritten, and tamper.

The chain under test is the whole v0.1b promise: a page render is looked at, an
equation is typed, a human signs, and every later check recomputes the digests
rather than trusting a stored "approved" flag. So the tamper tests each change
exactly one artifact and assert the verification *fails*: a check that only
passes on untouched input proves nothing.

No network, no OCR, no region crop: the PDF is built in ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty

from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK, main
from c5t.verification.packs.paper.sources import SourceStore

POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"

SYMBOLS_TOML = (
    '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "mechanical power"\n\n'
    '[[symbol]]\nname = "rho"\nunit = "kg/m^3"\ndescription = "air density"\n\n'
    '[[symbol]]\nname = "A"\nunit = "m^2"\ndescription = "disc area"\n\n'
    '[[symbol]]\nname = "v"\nunit = "m/s"\ndescription = "wind speed"\n'
)


def _pdf(*, pages: int = 1, text: str = "P = 1/2 rho A v^3") -> bytes:
    document = pymupdf.open()
    for index in range(pages):
        document.new_page().insert_text((72, 72), f"{text} p{index + 1}")
    try:
        return document.tobytes()
    finally:
        document.close()


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    """A corpus with one PDF source, a symbol table and a pending equation."""
    root = tmp_path / "corpus"
    source = tmp_path / "paper.pdf"
    source.write_bytes(_pdf())
    assert (
        main(
            [
                "add",
                "--root",
                str(root),
                "--id",
                "pdf:betz",
                "--pdf",
                str(source),
                "--page",
                "1",
                "--title",
                "Actuator disc",
            ]
        )
        == EXIT_OK
    )
    (root / "papers" / "pdf_betz" / "symbols.toml").write_text(SYMBOLS_TOML, encoding="utf-8")
    assert (
        main(
            [
                "equation",
                "--root",
                str(root),
                "--id",
                "pdf:betz",
                "--label",
                "eq:power",
                "--latex",
                POWER_TEX,
                "--page",
                "1",
            ]
        )
        == EXIT_OK
    )
    return root


@pytest.fixture
def approved(corpus: Path) -> Path:
    """The corpus with the pending equation approved by a human."""
    assert (
        main(
            [
                "approve",
                "--root",
                str(corpus),
                "--id",
                "pdf:betz",
                "--label",
                "eq:power",
                "--approver",
                "Owner",
            ],
            stdin=confirming_tty(POWER_TEX),
        )
        == EXIT_OK
    )
    return corpus


def _receipt(corpus: Path) -> Path:
    return corpus / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"


def _verify(corpus: Path, label: str = "eq:power") -> int:
    return main(["verify-receipt", "--root", str(corpus), "--id", "pdf:betz", "--label", label])


class TestEquationCommand:
    def test_a_pending_file_is_written_and_the_ledger_is_untouched(self, corpus: Path) -> None:
        pending = corpus / "papers" / "pdf_betz" / "pending" / "eq_power.json"
        assert pending.is_file()
        ledger = (corpus / "sources.toml").read_text(encoding="utf-8")
        assert "[[equation]]" not in ledger

    def test_the_pending_file_records_the_canonical_form(self, corpus: Path) -> None:
        payload = json.loads(
            (corpus / "papers" / "pdf_betz" / "pending" / "eq_power.json").read_text(
                encoding="utf-8"
            )
        )
        assert payload["sympy_srepr"].startswith("Equality(")
        assert payload["sympy_srepr"] == (
            "Equality(Symbol('P'), Mul(Integer(1), Pow(Integer(2), Integer(-1)), "
            "Symbol('A'), Symbol('rho'), Pow(Symbol('v'), Integer(3))))"
        )
        assert payload["free_symbols"] == ["A", "P", "rho", "v"]

    def test_an_unknown_symbol_is_refused(self, corpus: Path) -> None:
        code = main(
            [
                "equation",
                "--root",
                str(corpus),
                "--id",
                "pdf:betz",
                "--label",
                "eq:other",
                "--latex",
                r"P = m v",
                "--page",
                "1",
            ]
        )
        assert code == EXIT_ERROR
        assert not (corpus / "papers" / "pdf_betz" / "pending" / "eq_other.json").exists()

    def test_a_page_that_is_not_the_source_page_is_refused(self, corpus: Path) -> None:
        code = main(
            [
                "equation",
                "--root",
                str(corpus),
                "--id",
                "pdf:betz",
                "--label",
                "eq:other",
                "--latex",
                POWER_TEX,
                "--page",
                "2",
            ]
        )
        assert code == EXIT_ERROR

    def test_an_unknown_source_is_refused(self, corpus: Path) -> None:
        assert (
            main(
                [
                    "equation",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:nope",
                    "--label",
                    "eq:a",
                    "--latex",
                    "x = 1",
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )

    def test_a_tex_source_cannot_carry_an_equation(self, tmp_path: Path) -> None:
        root = tmp_path / "corpus"
        tex = tmp_path / "p.tex"
        tex.write_text(chr(92) + "documentclass{article}", encoding="utf-8")
        main(["add", "--root", str(root), "--id", "tex:1", "--tex", str(tex)])
        assert (
            main(
                [
                    "equation",
                    "--root",
                    str(root),
                    "--id",
                    "tex:1",
                    "--label",
                    "eq:a",
                    "--latex",
                    "x = 1",
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )

    def test_a_missing_symbol_table_is_refused(self, tmp_path: Path) -> None:
        root = tmp_path / "corpus"
        source = tmp_path / "p.pdf"
        source.write_bytes(_pdf())
        main(["add", "--root", str(root), "--id", "pdf:1", "--pdf", str(source), "--page", "1"])
        assert (
            main(
                [
                    "equation",
                    "--root",
                    str(root),
                    "--id",
                    "pdf:1",
                    "--label",
                    "eq:a",
                    "--latex",
                    "x = 1",
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )

    def test_an_offset_unit_in_the_table_is_refused(self, corpus: Path) -> None:
        (corpus / "papers" / "pdf_betz" / "symbols.toml").write_text(
            '[[symbol]]\nname = "P"\nunit = "degC"\ndescription = "temperature"\n',
            encoding="utf-8",
        )
        assert (
            main(
                [
                    "equation",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:other",
                    "--latex",
                    "P = 1",
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )

    def test_an_already_locked_label_is_refused(self, approved: Path) -> None:
        assert (
            main(
                [
                    "equation",
                    "--root",
                    str(approved),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:power",
                    "--latex",
                    POWER_TEX,
                    "--page",
                    "1",
                ]
            )
            == EXIT_ERROR
        )


class TestApprove:
    def test_approving_writes_a_receipt_and_locks_the_block(self, approved: Path) -> None:
        assert _receipt(approved).is_file()
        ledger = (approved / "sources.toml").read_text(encoding="utf-8")
        assert "[[equation]]" in ledger
        assert 'id = "pdf:betz#eq:power"' in ledger
        assert 'approved_by = "Owner"' in ledger

    def test_the_receipt_says_approved_and_carries_the_digests(self, approved: Path) -> None:
        payload = json.loads(_receipt(approved).read_text(encoding="utf-8"))
        assert payload["decision"] == "approved"
        assert payload["approver"] == "Owner"
        assert payload["equation_id"] == "pdf:betz#eq:power"
        assert payload["page"] == 1
        assert len(payload["pdf_sha256"]) == 64
        assert len(payload["png_sha256"]) == 64
        assert len(payload["symbols_sha256"]) == 64
        assert payload["approved_at"].endswith("Z")

    def test_the_receipt_hash_matches_its_pdf_and_render(self, approved: Path) -> None:
        payload = json.loads(_receipt(approved).read_text(encoding="utf-8"))
        paper = approved / "papers" / "pdf_betz"
        assert payload["pdf_sha256"] == _sha((paper / "source.pdf").read_bytes())
        assert payload["png_sha256"] == _sha((paper / "page-1.png").read_bytes())
        assert payload["symbols_sha256"] == _sha((paper / "symbols.toml").read_bytes())

    def test_the_approval_prints_the_evidence_it_is_signing(self, corpus: Path, capsys) -> None:
        capsys.readouterr()
        main(
            [
                "approve",
                "--root",
                str(corpus),
                "--id",
                "pdf:betz",
                "--label",
                "eq:power",
                "--approver",
                "Owner",
            ],
            stdin=confirming_tty(POWER_TEX),
        )
        out = capsys.readouterr().out
        assert "page-1.png" in out
        assert POWER_TEX in out
        assert "Equality(Symbol('P')" in out
        assert "rho" in out and "kg/m^3" in out
        assert "Owner" in out

    @pytest.mark.parametrize("approver", ["", "   "])
    def test_an_empty_approver_is_refused(self, corpus: Path, approver: str) -> None:
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:power",
                    "--approver",
                    approver,
                ]
            )
            == EXIT_ERROR
        )
        assert not _receipt(corpus).exists()
        assert "[[equation]]" not in (corpus / "sources.toml").read_text(encoding="utf-8")

    def test_a_second_approval_refuses_to_overwrite_the_receipt(self, approved: Path) -> None:
        before = _receipt(approved).read_bytes()
        code = main(
            [
                "approve",
                "--root",
                str(approved),
                "--id",
                "pdf:betz",
                "--label",
                "eq:power",
                "--approver",
                "Someone Else",
            ],
            stdin=confirming_tty(POWER_TEX),
        )
        assert code == EXIT_ERROR
        assert _receipt(approved).read_bytes() == before

    def test_approving_without_an_equation_is_refused(self, corpus: Path) -> None:
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:nope",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_a_pending_file_edited_after_parsing_is_refused(self, corpus: Path) -> None:
        pending = corpus / "papers" / "pdf_betz" / "pending" / "eq_power.json"
        payload = json.loads(pending.read_text(encoding="utf-8"))
        payload["sympy_srepr"] = "Symbol('tampered')"
        pending.write_text(json.dumps(payload), encoding="utf-8")
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:power",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_approving_a_changed_png_is_refused(self, corpus: Path) -> None:
        png = corpus / "papers" / "pdf_betz" / "page-1.png"
        png.write_bytes(png.read_bytes() + b"x")
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:power",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_the_note_is_accepted_and_printed(self, corpus: Path, capsys) -> None:
        capsys.readouterr()
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(corpus),
                    "--id",
                    "pdf:betz",
                    "--label",
                    "eq:power",
                    "--approver",
                    "Owner",
                    "--note",
                    "checked against eq. 4",
                ],
                stdin=confirming_tty(POWER_TEX),
            )
            == EXIT_OK
        )
        assert "checked against eq. 4" in capsys.readouterr().out


class TestVerify:
    def test_an_untouched_approval_verifies(self, approved: Path, capsys) -> None:
        capsys.readouterr()
        assert _verify(approved) == EXIT_OK
        assert "verified" in capsys.readouterr().out

    def test_an_unapproved_equation_has_no_receipt(self, corpus: Path) -> None:
        assert _verify(corpus) == EXIT_ERROR

    def test_a_tampered_png_fails(self, approved: Path) -> None:
        png = approved / "papers" / "pdf_betz" / "page-1.png"
        png.write_bytes(png.read_bytes() + b"changed")
        assert _verify(approved) == EXIT_FAIL

    def test_a_tampered_pdf_fails(self, approved: Path) -> None:
        pdf = approved / "papers" / "pdf_betz" / "source.pdf"
        pdf.write_bytes(pdf.read_bytes() + b"\n")
        assert _verify(approved) == EXIT_FAIL

    def test_a_tampered_symbol_table_fails(self, approved: Path) -> None:
        table = approved / "papers" / "pdf_betz" / "symbols.toml"
        table.write_text(SYMBOLS_TOML.replace('unit = "W"', 'unit = "kW"'), encoding="utf-8")
        assert _verify(approved) == EXIT_FAIL

    def test_a_tampered_latex_in_the_ledger_fails(self, approved: Path) -> None:
        ledger = approved / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(
            text.replace(f'latex = "{POWER_TEX}"'.replace("\\", "\\\\"), 'latex = "P = m v"'),
            encoding="utf-8",
        )
        SourceStore(approved)._write_manifest()
        assert _verify(approved) == EXIT_FAIL

    def test_a_tampered_srepr_in_the_ledger_fails(self, approved: Path) -> None:
        ledger = approved / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(
            text.replace('sympy_srepr = "Equality(', 'sympy_srepr = "Equality(x'), encoding="utf-8"
        )
        SourceStore(approved)._write_manifest()
        assert _verify(approved) == EXIT_FAIL

    def test_a_tampered_receipt_fails(self, approved: Path) -> None:
        receipt = _receipt(approved)
        payload = json.loads(receipt.read_text(encoding="utf-8"))
        payload["approver"] = "Someone Else"
        receipt.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        assert _verify(approved) == EXIT_FAIL

    def test_a_tampered_receipt_that_keeps_its_shape_fails_on_the_digest(
        self, approved: Path
    ) -> None:
        receipt = _receipt(approved)
        payload = json.loads(receipt.read_text(encoding="utf-8"))
        payload["page"] = 2
        receipt.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        assert _verify(approved) == EXIT_FAIL

    def test_a_deleted_receipt_fails(self, approved: Path) -> None:
        _receipt(approved).unlink()
        assert _verify(approved) == EXIT_FAIL

    def test_a_removed_pdf_fails(self, approved: Path) -> None:
        (approved / "papers" / "pdf_betz" / "source.pdf").unlink()
        assert _verify(approved) == EXIT_FAIL

    def test_every_failure_names_its_check(self, approved: Path, capsys) -> None:
        capsys.readouterr()
        (approved / "papers" / "pdf_betz" / "page-1.png").write_bytes(b"not a png")
        assert _verify(approved) == EXIT_FAIL
        out = capsys.readouterr().out
        assert "FAIL png" in out
        assert "PASS pdf" in out

    def test_verification_is_stable_across_two_runs(self, approved: Path) -> None:
        assert _verify(approved) == EXIT_OK
        assert _verify(approved) == EXIT_OK


class TestReceiptFile:
    def _write(self, root: Path, payload: dict[str, object], *, label: str = "eq:x") -> Path:
        from c5t.verification.packs.paper import receipts

        return receipts.write_receipt(root, "pdf:1", label, payload)

    def _payload(self) -> dict[str, object]:
        from c5t.verification.packs.paper import equations

        return equations.receipt_payload(
            equation="pdf:1#eq:x",
            approver="Owner",
            approved_at="2026-01-01T00:00:00Z",
            pdf_sha256="a" * 64,
            page=1,
            png_sha256="b" * 64,
            latex="x = 1",
            sympy_srepr="Equality(Symbol('x'), Integer(1))",
            symbols_sha256="c" * 64,
        )

    def test_a_receipt_is_canonical_json_with_sorted_keys(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, self._payload())
        text = path.read_text(encoding="utf-8")
        payload = json.loads(text)
        assert list(payload) == sorted(payload)
        assert text.endswith(chr(10))

    def test_the_file_name_is_derived_from_the_label(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, self._payload(), label="eq:power")
        assert path.name == "eq_power.approval.json"

    def test_a_hostile_label_cannot_escape_the_receipts_directory(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, self._payload(), label="../../escape")
        assert path.parent == tmp_path / "papers" / "pdf_1" / "receipts"

    def test_writing_twice_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import ReceiptError

        self._write(tmp_path, self._payload())
        with pytest.raises(ReceiptError, match="already exists"):
            self._write(tmp_path, self._payload())

    def test_loading_a_missing_receipt_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import ReceiptError, load_receipt

        with pytest.raises(ReceiptError, match="does not exist"):
            load_receipt(tmp_path / "nope.json")

    def test_loading_a_receipt_missing_a_key_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import ReceiptError, load_receipt

        path = self._write(tmp_path, self._payload())
        payload = json.loads(path.read_text(encoding="utf-8"))
        del payload["png_sha256"]
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ReceiptError, match="png_sha256"):
            load_receipt(path)

    def test_loading_a_receipt_that_is_not_approved_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import ReceiptError, load_receipt

        path = self._write(tmp_path, self._payload())
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["decision"] = "rejected"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ReceiptError, match="decision"):
            load_receipt(path)

    def test_loading_a_non_object_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import ReceiptError, load_receipt

        path = tmp_path / "bad.json"
        path.write_text("[]", encoding="utf-8")
        with pytest.raises(ReceiptError, match="JSON object"):
            load_receipt(path)

    def test_loading_invalid_json_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import ReceiptError, load_receipt

        path = tmp_path / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ReceiptError, match="not UTF-8 JSON"):
            load_receipt(path)

    def test_the_loaded_digest_is_of_the_file_bytes(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.receipts import load_receipt

        path = self._write(tmp_path, self._payload())
        assert load_receipt(path).sha256 == _sha(path.read_bytes())
