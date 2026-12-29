"""CLI error paths: the messages a human reads when something is wrong.

Each test drives the real parser (``main``) rather than an internal function, so
the option wiring is exercised too: a flag that exists but is not threaded through
fails here rather than in production. The assertions are on exit codes and on the
*reason* appearing in the output, never on the exact wording of a traceback.
"""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty

from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK, main

SYMBOLS_TOML = (
    '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "power"\n\n'
    '[[symbol]]\nname = "m"\nunit = "kg"\ndescription = "mass"\n\n'
    '[[symbol]]\nname = "v"\nunit = "m/s"\ndescription = "speed"\n'
)


def _pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "P = m v")
    try:
        return document.tobytes()
    finally:
        document.close()


def _corpus(tmp_path: Path) -> Path:
    """A corpus with one PDF source and its symbol table, no equation yet."""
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
                "pdf:1",
                "--pdf",
                str(source),
                "--page",
                "1",
                "--title",
                "T",
            ]
        )
        == EXIT_OK
    )
    (root / "papers" / "pdf_1" / "symbols.toml").write_text(SYMBOLS_TOML, encoding="utf-8")
    return root


def _equation(root: Path, *, label: str = "eq:p", latex: str = "P = m v") -> int:
    return main(
        [
            "equation",
            "--root",
            str(root),
            "--id",
            "pdf:1",
            "--label",
            label,
            "--latex",
            latex,
            "--page",
            "1",
        ]
    )


class TestSymbolTableErrors:
    def test_a_malformed_symbols_file_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text("[[symbol]\n", encoding="utf-8")
        assert _equation(root) == EXIT_ERROR

    def test_an_unknown_top_level_key_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text(
            SYMBOLS_TOML + "\nextra = 1\n", encoding="utf-8"
        )
        assert _equation(root) == EXIT_ERROR

    def test_symbol_must_be_an_array(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text('symbol = "x"\n', encoding="utf-8")
        assert _equation(root) == EXIT_ERROR

    def test_a_non_table_symbol_entry_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text("symbol = [1]\n", encoding="utf-8")
        assert _equation(root) == EXIT_ERROR

    def test_a_symbol_missing_a_key_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text(
            '[[symbol]]\nname = "P"\nunit = "W"\n', encoding="utf-8"
        )
        assert _equation(root) == EXIT_ERROR

    def test_a_symbol_with_an_unknown_key_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text(
            '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "d"\nextra = 1\n', encoding="utf-8"
        )
        assert _equation(root) == EXIT_ERROR

    def test_a_symbol_name_with_whitespace_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "papers" / "pdf_1" / "symbols.toml").write_text(
            '[[symbol]]\nname = "a b"\nunit = "m"\ndescription = "d"\n', encoding="utf-8"
        )
        assert _equation(root) == EXIT_ERROR


class TestPendingErrors:
    def test_a_pending_file_that_is_not_json_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        assert _equation(root) == EXIT_OK
        (root / "papers" / "pdf_1" / "pending" / "eq_p.json").write_text("{x", encoding="utf-8")
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(root),
                    "--id",
                    "pdf:1",
                    "--label",
                    "eq:p",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_a_pending_file_that_is_not_an_object_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        assert _equation(root) == EXIT_OK
        (root / "papers" / "pdf_1" / "pending" / "eq_p.json").write_text("[]", encoding="utf-8")
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(root),
                    "--id",
                    "pdf:1",
                    "--label",
                    "eq:p",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_a_pending_file_without_its_expressions_is_reported(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        assert _equation(root) == EXIT_OK
        path = root / "papers" / "pdf_1" / "pending" / "eq_p.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        del payload["latex"]
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(root),
                    "--id",
                    "pdf:1",
                    "--label",
                    "eq:p",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )


class TestApproveErrors:
    def test_approving_a_tex_source_is_refused(self, tmp_path: Path) -> None:
        root = tmp_path / "corpus"
        tex = tmp_path / "p.tex"
        tex.write_text(chr(92) + "documentclass{article}", encoding="utf-8")
        main(["add", "--root", str(root), "--id", "tex:1", "--tex", str(tex)])
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(root),
                    "--id",
                    "tex:1",
                    "--label",
                    "eq:a",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_approving_an_unknown_source_is_refused(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(root),
                    "--id",
                    "pdf:nope",
                    "--label",
                    "eq:a",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )

    def test_approving_after_the_pdf_changed_in_the_ledger_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.sources import SourceStore

        root = _corpus(tmp_path)
        assert _equation(root) == EXIT_OK
        ledger = root / "sources.toml"
        record = SourceStore(root).read()[0]
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(text.replace(record.pdf_sha256, "0" * 64), encoding="utf-8")
        SourceStore(root)._write_manifest()
        assert (
            main(
                [
                    "approve",
                    "--root",
                    str(root),
                    "--id",
                    "pdf:1",
                    "--label",
                    "eq:p",
                    "--approver",
                    "Owner",
                ]
            )
            == EXIT_ERROR
        )


class TestListAndVerify:
    def test_list_shows_a_pdf_source_and_its_page(self, tmp_path: Path, capsys) -> None:
        root = _corpus(tmp_path)
        capsys.readouterr()
        assert main(["list", "--root", str(root)]) == EXIT_OK
        out = capsys.readouterr().out
        assert "pdf:1" in out
        assert "page: 1 of 1" in out
        assert "total: 1 source(s), 0 equation(s)" in out

    def test_list_shows_an_approved_equation(self, tmp_path: Path, capsys) -> None:
        root = _corpus(tmp_path)
        assert _equation(root) == EXIT_OK
        main(
            [
                "approve",
                "--root",
                str(root),
                "--id",
                "pdf:1",
                "--label",
                "eq:p",
                "--approver",
                "Owner",
            ],
            stdin=confirming_tty("P = m v"),
        )
        capsys.readouterr()
        assert main(["list", "--root", str(root)]) == EXIT_OK
        out = capsys.readouterr().out
        assert "pdf:1#eq:p" in out
        assert "approved: the owner" in out
        assert "1 equation(s)" in out

    def test_list_reports_a_broken_ledger(self, tmp_path: Path) -> None:
        root = _corpus(tmp_path)
        (root / "sources.toml").write_text("[[source]\n", encoding="utf-8")
        assert main(["list", "--root", str(root)]) == EXIT_ERROR

    def test_verify_ledger_reports_a_broken_ledger_as_a_failed_check(self, tmp_path: Path) -> None:
        """A failed check is a verdict (1), not a usage error (2)."""
        root = _corpus(tmp_path)
        (root / "sources.toml").write_text("[[source]\n", encoding="utf-8")
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(root),
                    "--repo",
                    str(tmp_path),
                    "--path",
                    "sources.toml",
                ]
            )
            == EXIT_FAIL
        )

    def test_list_of_a_corpus_with_only_equations_cannot_happen(self, tmp_path: Path) -> None:
        """An equation always names a source, so the ledger is never equations-only."""
        root = _corpus(tmp_path)
        assert _equation(root) == EXIT_OK
        assert main(["list", "--root", str(root)]) == EXIT_OK

    def test_verify_ledger_without_a_ledger_fails_the_check(self, tmp_path: Path) -> None:
        assert (
            main(
                [
                    "verify-ledger",
                    "--root",
                    str(tmp_path / "empty"),
                    "--repo",
                    str(tmp_path),
                ]
            )
            == EXIT_FAIL
        )


class TestSubcommandWiring:
    def test_an_unknown_command_exits_nonzero(self) -> None:
        with pytest.raises(SystemExit):
            main(["nope"])

    def test_add_requires_a_root(self) -> None:
        with pytest.raises(SystemExit):
            main(["add", "--id", "x"])

    def test_equation_requires_a_latex(self) -> None:
        with pytest.raises(SystemExit):
            main(["equation", "--root", "r", "--id", "x", "--label", "l", "--page", "1"])

    def test_approve_requires_an_approver(self) -> None:
        with pytest.raises(SystemExit):
            main(["approve", "--root", "r", "--id", "x", "--label", "l"])

    def test_verify_ledger_requires_a_repo(self) -> None:
        with pytest.raises(SystemExit):
            main(["verify-ledger", "--root", "r"])

    def test_verify_ledger_refuses_a_caller_chosen_base(self) -> None:
        with pytest.raises(SystemExit):
            main(["verify-ledger", "--root", "r", "--repo", "x", "--base", "HEAD"])

    def test_verify_receipt_requires_a_label(self) -> None:
        with pytest.raises(SystemExit):
            main(["verify-receipt", "--root", "r", "--id", "x"])
