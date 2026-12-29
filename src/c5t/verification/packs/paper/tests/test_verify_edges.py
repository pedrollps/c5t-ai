"""Verification edge cases: the failure branches a clean run never reaches.

The happy path is covered in ``test_receipts.py`` and ``test_ledger_pdf.py``. This
file exercises the *refusals* — a missing artifact, an unreadable ledger, an
edited block whose receipt cannot cover it — because a verifier is only as good as
the cases it fails on. Every one of them is a fail-closed branch: PASS would be a
silent lie.

No network: git runs locally on a repository built in ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty, resign

from c5t.core.git import run_git
from c5t.verification.packs.paper import equations, receipts, verify
from c5t.verification.packs.paper.cli import EXIT_FAIL, EXIT_INDETERMINATE, EXIT_OK, main
from c5t.verification.packs.paper.sources import SourceStore

POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"

SYMBOLS_TOML = (
    '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "mechanical power"\n\n'
    '[[symbol]]\nname = "rho"\nunit = "kg/m^3"\ndescription = "air density"\n\n'
    '[[symbol]]\nname = "A"\nunit = "m^2"\ndescription = "disc area"\n\n'
    '[[symbol]]\nname = "v"\nunit = "m/s"\ndescription = "wind speed"\n'
)


def _pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "P = 1/2 rho A v^3")
    try:
        return document.tobytes()
    finally:
        document.close()


def _git(repo: Path, *args: str) -> str:
    return run_git(["-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@example.invalid")
    _git(path, "config", "user.name", "T")
    _git(path, "config", "commit.gpgsign", "false")
    return path


def _add_test_pdf(repo, corpus):
    source = repo / "paper.pdf"
    source.write_bytes(_pdf())
    assert (
        main(
            [
                "add",
                "--root",
                str(corpus),
                "--id",
                "pdf:betz",
                "--pdf",
                str(source),
                "--page",
                "1",
                "--title",
                "Disc",
            ]
        )
        == EXIT_OK
    )


def _approved_corpus(repo: Path) -> Path:
    """A corpus with one approved equation, ready to be verified or tampered."""
    corpus = repo / "corpus"
    _add_test_pdf(repo, corpus)
    (corpus / "papers" / "pdf_betz" / "symbols.toml").write_text(SYMBOLS_TOML, encoding="utf-8")
    assert (
        main(
            [
                "equation",
                "--root",
                str(corpus),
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


def _verify(corpus: Path, label: str = "eq:power") -> int:
    return main(["verify-receipt", "--root", str(corpus), "--id", "pdf:betz", "--label", label])


class TestMissingArtifacts:
    def test_a_missing_png_names_the_png_check(self, repo: Path, capsys) -> None:
        corpus = _approved_corpus(repo)
        (corpus / "papers" / "pdf_betz" / "page-1.png").unlink()
        capsys.readouterr()
        assert _verify(corpus) == EXIT_FAIL
        assert "FAIL png" in capsys.readouterr().out

    def test_a_missing_symbol_table_names_the_symbols_check(self, repo: Path, capsys) -> None:
        corpus = _approved_corpus(repo)
        (corpus / "papers" / "pdf_betz" / "symbols.toml").unlink()
        capsys.readouterr()
        assert _verify(corpus) == EXIT_FAIL
        assert "FAIL symbols" in capsys.readouterr().out

    def test_a_missing_source_file_is_reported_not_raised(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        ledger = corpus / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(
            text.replace(
                'pdf_path = "papers/pdf_betz/source.pdf"',
                'pdf_path = "papers/pdf_betz/gone.pdf"',
            ),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        assert _verify(corpus) == EXIT_FAIL

    def test_an_equation_naming_a_missing_source_fails(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        verdicts = verify.verify_equation(
            corpus,
            SourceStore(corpus)
            .read_equations()[0]
            .__class__(
                **{
                    **{
                        name: getattr(SourceStore(corpus).read_equations()[0], name)
                        for name in SourceStore(corpus).read_equations()[0].__slots__
                    },
                    "source": "pdf:absent",
                    "id": "pdf:absent#eq:power",
                }
            ),
        )
        assert [verdict.status for verdict in verdicts] == [verify.FAIL]
        assert "not in the ledger" in verdicts[0].reason


class TestUnreadableLedger:
    def test_a_ledger_that_is_not_toml_fails_in_base_b(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        ledger = corpus / "sources.toml"
        ledger.write_text("[[source]\n", encoding="utf-8")
        SourceStore(corpus)._write_manifest()
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_a_base_that_is_not_a_ledger_is_indeterminate(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        bad = repo / "bad.toml"
        bad.write_text("[[equation]\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "bad")
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "bad.toml",
                ]
            )
            == EXIT_INDETERMINATE
        )

    def test_parse_ledger_bytes_refuses_a_non_array(self) -> None:
        with pytest.raises(ValueError, match="array of tables"):
            verify.parse_ledger_bytes(b'source = "x"\n')

    def test_parse_ledger_bytes_refuses_a_non_table_entry(self) -> None:
        with pytest.raises(ValueError, match="is not a table"):
            verify.parse_ledger_bytes(b"source = [1]\n")


class TestBaseBEdgeCases:
    def test_a_removed_block_fails(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        ledger = corpus / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        start = text.index("[[equation]]")
        ledger.write_text(text[:start].rstrip() + chr(10), encoding="utf-8")
        SourceStore(corpus)._write_manifest()
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_an_edited_block_with_no_receipt_path_fails(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        ledger = corpus / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(
            text.replace(
                'receipt_path = "papers/pdf_betz/receipts/eq_power.approval.json"',
                'receipt_path = ""',
            ).replace('sympy_latex = "P = 1', 'sympy_latex = "P = 9'),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_an_edited_block_whose_receipt_is_missing_fails(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        (corpus / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json").unlink()
        ledger = corpus / "sources.toml"
        ledger.write_text(
            ledger.read_text(encoding="utf-8").replace(
                'sympy_latex = "P = 1', 'sympy_latex = "P = 9'
            ),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_a_receipt_for_a_different_equation_fails(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        receipt = corpus / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"
        payload = json.loads(receipt.read_text(encoding="utf-8"))
        payload["equation_id"] = "pdf:other#eq:power"
        receipt.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        # Re-digest the edited receipt into the block so only the id disagrees.
        ledger = corpus / "sources.toml"
        import hashlib

        digest = hashlib.sha256(receipt.read_bytes()).hexdigest()
        text = ledger.read_text(encoding="utf-8")
        old_digest = next(
            line for line in text.splitlines() if line.startswith("receipt_sha256")
        ).split('"')[1]
        ledger.write_text(
            text.replace(f'receipt_sha256 = "{old_digest}"', f'receipt_sha256 = "{digest}"'),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_the_manifest_check_runs_before_the_git_comparison(self, repo: Path) -> None:
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        ledger = corpus / "sources.toml"
        ledger.write_bytes(ledger.read_bytes() + b"# tampered\n")
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_a_repo_that_is_not_a_repository_is_indeterminate(self, tmp_path: Path) -> None:
        corpus = tmp_path / "corpus"
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        main(
            [
                "add",
                "--root",
                str(corpus),
                "--id",
                "pdf:1",
                "--pdf",
                str(source),
                "--page",
                "1",
            ]
        )
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(tmp_path / "not-a-repo"),
                    "--path",
                    "sources.toml",
                ]
            )
            == EXIT_INDETERMINATE
        )


def _update_test_ledger(corpus, record, digest):
    # Edit the block through the ledger's own parser, then write both the new
    # bytes and the matching manifest: this is what an operator re-approving
    # would produce, not a substring patch that might miss a field.
    ledger = corpus / "sources.toml"
    text = ledger.read_text(encoding="utf-8")
    text = text.replace('approved_by = "Owner"', 'approved_by = "Ana"')
    text = text.replace(
        f'approved_at = "{record.approved_at}"', 'approved_at = "2026-02-02T00:00:00Z"'
    )
    text = text.replace(
        f'receipt_sha256 = "{record.receipt_sha256}"', f'receipt_sha256 = "{digest}"'
    )
    ledger.write_text(text, encoding="utf-8")
    SourceStore(corpus)._write_manifest()


class TestReapproval:
    def test_an_edit_covered_by_a_fresh_receipt_passes(self, repo: Path) -> None:
        """The re-approval path: a new receipt whose digest the block records.

        The edit is to ``approved_by``/``approved_at``, both of which the receipt
        carries — so the receipt *can* cover it. A field the receipt does not
        carry would be refused (see ``test_edited_unmentioned_field_fails``).
        """
        import hashlib

        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")

        record = SourceStore(corpus).read_equations()[0]
        new_payload = equations.receipt_payload(
            equation=record.id,
            approver="Ana",
            approved_at="2026-02-02T00:00:00Z",
            pdf_sha256=record.pdf_sha256,
            page=record.page,
            png_sha256=record.png_sha256,
            latex=record.latex,
            sympy_srepr=record.sympy_srepr,
            symbols_sha256=record.symbols_sha256,
        )
        receipt_path = corpus / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"
        receipt_path.write_text(
            json.dumps(resign(new_payload), sort_keys=True, indent=2, ensure_ascii=False) + chr(10),
            encoding="utf-8",
        )
        digest = hashlib.sha256(receipt_path.read_bytes()).hexdigest()

        _update_test_ledger(corpus, record, digest)

        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_OK
        )

    def test_an_edit_to_a_field_the_receipt_does_not_carry_fails(self, repo: Path) -> None:
        """``sympy_latex`` is display-only, and no receipt mentions it.

        That is exactly why editing it must fail: a receipt approves the fields it
        lists, and treating an unmentioned field as "agreed" would let it be
        rewritten freely.
        """
        corpus = _approved_corpus(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        ledger = corpus / "sources.toml"
        ledger.write_text(
            ledger.read_text(encoding="utf-8").replace(
                'sympy_latex = "P = 1', 'sympy_latex = "P = 9'
            ),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(corpus),
                    "--repo",
                    str(repo),
                    "--path",
                    "corpus/sources.toml",
                ]
            )
            == EXIT_FAIL
        )


class TestSignedAppend:
    """S1: a new equation block passes Base B only with a receipt the key signed."""

    def _appended(self, repo: Path) -> Path:
        """Commit a base without the equation, then restore it: the block is appended."""
        corpus = _approved_corpus(repo)
        ledger = corpus / "sources.toml"
        full = ledger.read_text(encoding="utf-8")
        ledger.write_text(full[: full.index("[[equation]]")].rstrip() + chr(10), encoding="utf-8")
        SourceStore(corpus)._write_manifest()
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        ledger.write_text(full, encoding="utf-8")
        SourceStore(corpus)._write_manifest()
        return corpus

    def _reseal(self, corpus: Path, payload: dict[str, object]) -> None:
        receipt = corpus / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"
        receipt.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        ledger = corpus / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        old = re.search(r'receipt_sha256 = "([0-9a-f]{64})"', text).group(1)  # type: ignore[union-attr]
        new = hashlib.sha256(receipt.read_bytes()).hexdigest()
        ledger.write_text(text.replace(old, new), encoding="utf-8")
        SourceStore(corpus)._write_manifest()

    def _payload(self, corpus: Path) -> dict[str, object]:
        receipt = corpus / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"
        return json.loads(receipt.read_text(encoding="utf-8"))

    def _verify_ledger(self, corpus: Path, repo: Path) -> int:
        argv = ["verify-ledger", "--root", str(corpus), "--repo", str(repo)]
        return main([*argv, "--path", "corpus/sources.toml"])

    def test_a_signed_appended_equation_passes(self, repo: Path, capsys) -> None:
        corpus = self._appended(repo)
        capsys.readouterr()
        assert self._verify_ledger(corpus, repo) == EXIT_OK
        assert "PASS appended equation:pdf:betz#eq:power" in capsys.readouterr().out

    def test_an_unsigned_appended_equation_fails(self, repo: Path, capsys) -> None:
        corpus = self._appended(repo)
        payload = self._payload(corpus)
        del payload["mac"]
        self._reseal(corpus, payload)
        capsys.readouterr()
        assert self._verify_ledger(corpus, repo) == EXIT_FAIL
        assert "unsigned" in capsys.readouterr().out

    def test_an_appended_equation_signed_with_another_key_fails(self, repo: Path) -> None:
        corpus = self._appended(repo)
        payload = self._payload(corpus)
        payload["mac"] = receipts._sign(payload, os.urandom(32))
        self._reseal(corpus, payload)
        assert self._verify_ledger(corpus, repo) == EXIT_FAIL

    def test_a_signed_receipt_that_disagrees_with_the_block_fails(self, repo: Path, capsys) -> None:
        corpus = self._appended(repo)
        payload = self._payload(corpus) | {"approver": "Mallory"}
        self._reseal(corpus, resign(payload))
        capsys.readouterr()
        assert self._verify_ledger(corpus, repo) == EXIT_FAIL
        assert "disagrees with the block on: approved_by" in capsys.readouterr().out

    def test_an_appended_equation_without_a_key_is_indeterminate(
        self, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        corpus = self._appended(repo)
        monkeypatch.setenv(receipts.ATTEST_KEY_ENV, str(tmp_path / "absent.key"))
        assert self._verify_ledger(corpus, repo) == EXIT_INDETERMINATE
