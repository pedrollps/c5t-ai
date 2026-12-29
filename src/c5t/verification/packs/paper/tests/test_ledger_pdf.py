"""Ledger tests for v0.1b: PDF/equation blocks, Base B, and the append gate.

"Append-only" is a claim about a comparison against a revision, so these tests
build a real ``git`` repository in ``tmp_path`` and compare against real commits.
There is no network: ``git`` is local, and the ledger never leaves the disk.

The Base B matrix the brief asks for, one test each:

* an untouched ledger passes;
* an appended block passes;
* an edited existing block fails;
* an approved edit passes;
* a missing base file bootstraps;
* a path with spaces works.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty

from c5t.core.git import run_git
from c5t.verification.packs.paper import verify
from c5t.verification.packs.paper.cli import EXIT_FAIL, EXIT_INDETERMINATE, EXIT_OK, main
from c5t.verification.packs.paper.sources import SourceRecord, SourceStore, sha256_bytes

POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"

SYMBOLS_TOML = (
    '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "mechanical power"\n\n'
    '[[symbol]]\nname = "rho"\nunit = "kg/m^3"\ndescription = "air density"\n\n'
    '[[symbol]]\nname = "A"\nunit = "m^2"\ndescription = "disc area"\n\n'
    '[[symbol]]\nname = "v"\nunit = "m/s"\ndescription = "wind speed"\n'
)


def _pdf(*, text: str = "P = 1/2 rho A v^3") -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), text)
    try:
        return document.tobytes()
    finally:
        document.close()


def _git(repo: Path, *args: str) -> str:
    """Run one git command in ``repo`` and return stdout."""
    completed = run_git(["-C", str(repo), *args], capture_output=True, text=True, check=True)
    return completed.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository with a corpus inside it, committed as the base."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "test@example.invalid")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "commit.gpgsign", "false")
    # Checkouts below must not rewrite the ledger's line endings.
    _git(path, "config", "core.autocrlf", "false")
    return path


def _commit(repo: Path, message: str = "c") -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _base_commit(repo: Path) -> str:
    """Commit everything and return the revision, for use as Base B."""
    return _commit(repo, "base")


def _add_pdf(repo: Path, *, source_id: str = "pdf:betz", title: str = "Actuator disc") -> Path:
    corpus = repo / "corpus"
    source = repo / f"{source_id.replace(':', '_')}.pdf"
    source.write_bytes(_pdf())
    code = main(
        [
            "add",
            "--root",
            str(corpus),
            "--id",
            source_id,
            "--pdf",
            str(source),
            "--page",
            "1",
            "--title",
            title,
        ]
    )
    assert code == EXIT_OK
    return corpus


def _symbols(corpus: Path, source_id: str = "pdf:betz") -> None:
    (corpus / "papers" / source_id.replace(":", "_") / "symbols.toml").write_text(
        SYMBOLS_TOML, encoding="utf-8"
    )


def _approve(corpus: Path, *, label: str = "eq:power", approver: str = "Owner") -> int:
    return main(
        [
            "approve",
            "--root",
            str(corpus),
            "--id",
            "pdf:betz",
            "--label",
            label,
            "--approver",
            approver,
        ],
        stdin=confirming_tty(POWER_TEX),
    )


def _verify_ledger(
    repo: Path, path: str = "corpus/sources.toml", corpus: Path | None = None
) -> int:
    return main(
        [
            "verify-ledger",
            "--root",
            str(repo / "corpus" if corpus is None else corpus),
            "--repo",
            str(repo),
            "--path",
            path,
        ]
    )


class TestV01aStillParses:
    def test_a_v01a_source_block_still_reads(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(
            SourceRecord(
                id="arxiv:2404.03647",
                kind="arxiv",
                title="Control",
                tex_sha256=sha256_bytes(b"tex"),
                tex_path="papers/arxiv_2404.03647/main.tex",
                added_at="2026-01-01T00:00:00Z",
                labels=("eq:a",),
            )
        )
        record = store.read()[0]
        assert record.kind == "arxiv"
        assert record.tex_sha256 == sha256_bytes(b"tex")
        assert record.pdf_sha256 is None

    def test_a_tex_add_still_works_next_to_a_pdf(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        tex = repo / "paper.tex"
        tex.write_text(chr(92) + "documentclass{article}", encoding="utf-8")
        assert main(["add", "--root", str(corpus), "--id", "tex:1", "--tex", str(tex)]) == EXIT_OK
        assert len(SourceStore(corpus).read()) == 2

    def test_an_old_ledger_and_a_new_one_parse_together(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        store = SourceStore(corpus)
        store.append(
            SourceRecord(
                id="arxiv:1",
                kind="local_tex",
                title="Old",
                tex_sha256=sha256_bytes(b"t"),
                tex_path="papers/arxiv_1/main.tex",
                added_at="2026-01-01T00:00:00Z",
            )
        )
        kinds = [record.kind for record in SourceStore(corpus).read()]
        assert kinds == ["local_pdf", "local_tex"]


class TestAppendGate:
    def test_only_an_approved_equation_is_appended(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _symbols(corpus)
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
        assert "[[equation]]" not in (corpus / "sources.toml").read_text(encoding="utf-8")
        assert _approve(corpus) == EXIT_OK
        assert "[[equation]]" in (corpus / "sources.toml").read_text(encoding="utf-8")

    def test_an_equation_for_an_unknown_source_is_refused(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.sources import EquationRecord, SourceStoreError

        store = SourceStore(tmp_path)
        record = EquationRecord(
            id="pdf:nope#eq:a",
            source="pdf:nope",
            label="eq:a",
            latex="x = 1",
            sympy_srepr="Equality(Symbol('x'), Integer(1))",
            sympy_latex="x = 1",
            page=1,
            symbols=(("x", "m"),),
            symbols_path="papers/pdf_nope/symbols.toml",
            symbols_sha256="a" * 64,
            pdf_sha256="b" * 64,
            png_sha256="c" * 64,
            approved_by="Owner",
            approved_at="2026-01-01T00:00:00Z",
            receipt_path="papers/pdf_nope/receipts/eq_a.approval.json",
            receipt_sha256="d" * 64,
        )
        with pytest.raises(SourceStoreError, match="not recorded"):
            store.append_equation(record)

    def test_an_equation_on_the_wrong_page_is_refused(self, repo: Path) -> None:
        from c5t.verification.packs.paper.sources import EquationRecord, SourceStoreError

        corpus = _add_pdf(repo)
        record = EquationRecord(
            id="pdf:betz#eq:a",
            source="pdf:betz",
            label="eq:a",
            latex="x = 1",
            sympy_srepr="Equality(Symbol('x'), Integer(1))",
            sympy_latex="x = 1",
            page=2,
            symbols=(("x", "m"),),
            symbols_path="papers/pdf_betz/symbols.toml",
            symbols_sha256="a" * 64,
            pdf_sha256=SourceStore(corpus).read()[0].pdf_sha256,
            png_sha256=SourceStore(corpus).read()[0].png_sha256,
            approved_by="Owner",
            approved_at="2026-01-01T00:00:00Z",
            receipt_path="papers/pdf_betz/receipts/eq_a.approval.json",
            receipt_sha256="d" * 64,
        )
        with pytest.raises(SourceStoreError, match="rendered page"):
            store_error = store_error = SourceStore(corpus)
            store_error.append_equation(record)

    def test_an_equation_naming_a_different_pdf_digest_is_refused(self, repo: Path) -> None:
        from c5t.verification.packs.paper.sources import EquationRecord, SourceStoreError

        corpus = _add_pdf(repo)
        source = SourceStore(corpus).read()[0]
        record = EquationRecord(
            id="pdf:betz#eq:a",
            source="pdf:betz",
            label="eq:a",
            latex="x = 1",
            sympy_srepr="Equality(Symbol('x'), Integer(1))",
            sympy_latex="x = 1",
            page=1,
            symbols=(("x", "m"),),
            symbols_path="papers/pdf_betz/symbols.toml",
            symbols_sha256="a" * 64,
            pdf_sha256="0" * 64,
            png_sha256=source.png_sha256,
            approved_by="Owner",
            approved_at="2026-01-01T00:00:00Z",
            receipt_path="papers/pdf_betz/receipts/eq_a.approval.json",
            receipt_sha256="d" * 64,
        )
        with pytest.raises(SourceStoreError, match="pdf_sha256"):
            SourceStore(corpus).append_equation(record)

    def test_a_duplicate_equation_id_is_refused(self, repo: Path) -> None:
        from c5t.verification.packs.paper.sources import EquationRecord, SourceExistsError

        corpus = _add_pdf(repo)
        _symbols(corpus)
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
        assert _approve(corpus) == EXIT_OK
        locked = SourceStore(corpus).read_equations()[0]
        # ``slots=True``: rebuild field by field rather than touching ``__dict__``.
        fields = {name: getattr(locked, name) for name in locked.__slots__}
        duplicate = EquationRecord(**{**fields, "receipt_sha256": "e" * 64})
        with pytest.raises(SourceExistsError, match="already recorded"):
            SourceStore(corpus).append_equation(duplicate)


class TestBaseB:
    def test_an_untouched_ledger_passes(self, repo: Path) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        assert _verify_ledger(repo) == EXIT_OK

    def test_an_appended_block_passes(self, repo: Path) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        _add_pdf(repo, source_id="pdf:other", title="Other")
        assert _verify_ledger(repo) == EXIT_OK

    def test_an_appended_approved_equation_passes(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _symbols(corpus)
        _base_commit(repo)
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
        assert _approve(corpus) == EXIT_OK
        assert _verify_ledger(repo) == EXIT_OK

    def test_an_edited_source_block_fails(self, repo: Path) -> None:
        corpus = _add_pdf(repo, title="Original")
        _base_commit(repo)
        ledger = corpus / "sources.toml"
        ledger.write_text(
            ledger.read_text(encoding="utf-8").replace('title = "Original"', 'title = "Edited"'),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        assert _verify_ledger(repo) == EXIT_FAIL

    def test_an_edited_approved_equation_block_fails(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _symbols(corpus)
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
        assert _approve(corpus) == EXIT_OK
        _base_commit(repo)
        ledger = corpus / "sources.toml"
        text = ledger.read_text(encoding="utf-8")
        ledger.write_text(
            text.replace('sympy_latex = "P = 1', 'sympy_latex = "P = 9'), encoding="utf-8"
        )
        SourceStore(corpus)._write_manifest()
        assert _verify_ledger(repo) == EXIT_FAIL

    def test_an_edited_locked_latex_fails_even_with_the_old_receipt(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _symbols(corpus)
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
        assert _approve(corpus) == EXIT_OK
        _base_commit(repo)
        ledger = corpus / "sources.toml"
        escaped = POWER_TEX.replace("\\", "\\\\")
        ledger.write_text(
            ledger.read_text(encoding="utf-8").replace(escaped, "P = m v"), encoding="utf-8"
        )
        SourceStore(corpus)._write_manifest()
        assert _verify_ledger(repo) == EXIT_FAIL

    def test_a_missing_base_file_bootstraps(self, repo: Path) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        assert _verify_ledger(repo, path="never/existed.toml") == EXIT_OK

    def test_a_revision_that_does_not_exist_is_indeterminate(self, repo: Path) -> None:
        """Library seam only: the CLI cannot be given a revision at all."""
        corpus = _add_pdf(repo)
        verdicts = verify.verify_ledger(corpus, repo=repo, base="0" * 40)
        assert [v.status for v in verdicts] == [verify.INDETERMINATE]

    def test_a_revision_that_is_not_a_commit_is_indeterminate(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _base_commit(repo)
        verdicts = verify.verify_ledger(corpus, repo=repo, base="HEAD:corpus/sources.toml")
        assert [v.status for v in verdicts] == [verify.INDETERMINATE]


class TestProtectedBase:
    """Base B is ``merge-base refs/heads/main HEAD``, never a caller's choice."""

    def test_the_cli_has_no_base_option(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _base_commit(repo)
        argv = ["verify-ledger", "--root", str(corpus), "--repo", str(repo), "--base", "HEAD"]
        with pytest.raises(SystemExit) as exc:
            main(argv)
        assert exc.value.code == 2

    def test_a_tampered_ledger_committed_on_a_branch_fails_against_main(self, repo: Path) -> None:
        """The old bypass: commit the edit, then compare HEAD with itself."""
        corpus = _add_pdf(repo, title="Original")
        base = _base_commit(repo)
        _git(repo, "checkout", "-q", "-b", "work")
        ledger = corpus / "sources.toml"
        ledger.write_text(
            ledger.read_text(encoding="utf-8").replace('title = "Original"', 'title = "Edited"'),
            encoding="utf-8",
        )
        SourceStore(corpus)._write_manifest()
        _commit(repo, "tamper")
        assert verify.protected_base(repo) == base
        assert _verify_ledger(repo) == EXIT_FAIL

    def test_the_base_is_the_merge_base_not_the_tip_of_main(self, repo: Path) -> None:
        _add_pdf(repo)
        base = _base_commit(repo)
        _git(repo, "checkout", "-q", "-b", "work")
        _add_pdf(repo, source_id="pdf:other", title="Other")
        _commit(repo, "append on work")
        _git(repo, "checkout", "-q", "main")
        (repo / "unrelated.txt").write_text("x", encoding="utf-8")
        _commit(repo, "main moves on")
        _git(repo, "checkout", "-q", "work")
        assert verify.protected_base(repo) == base
        assert _verify_ledger(repo) == EXIT_OK

    def test_a_repo_without_main_is_indeterminate(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "trunk")
        _git(repo, "config", "user.email", "test@example.invalid")
        _git(repo, "config", "user.name", "Test")
        _git(repo, "config", "commit.gpgsign", "false")
        _add_pdf(repo)
        _commit(repo)
        assert _verify_ledger(repo) == EXIT_INDETERMINATE

    def test_a_tag_named_main_is_ambiguous_and_indeterminate(self, repo: Path) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        _git(repo, "tag", "main")
        assert _verify_ledger(repo) == EXIT_INDETERMINATE

    def test_a_directory_that_is_not_a_repository_is_indeterminate(self, tmp_path: Path) -> None:
        corpus = _add_pdf(tmp_path)
        assert _verify_ledger(tmp_path, corpus=corpus) == EXIT_INDETERMINATE

    def test_an_unborn_head_is_indeterminate(self, repo: Path) -> None:
        _add_pdf(repo)
        assert _verify_ledger(repo) == EXIT_INDETERMINATE

    def test_unrelated_histories_are_indeterminate(self, repo: Path) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        _git(repo, "checkout", "-q", "--orphan", "other")
        _commit(repo, "orphan")
        with pytest.raises(ValueError, match="no merge-base"):
            verify.protected_base(repo)
        assert _verify_ledger(repo) == EXIT_INDETERMINATE

    def test_a_criss_cross_merge_has_no_single_base(self, repo: Path) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        _git(repo, "checkout", "-q", "-b", "work")
        (repo / "w.txt").write_text("w", encoding="utf-8")
        work1 = _commit(repo, "w1")
        _git(repo, "checkout", "-q", "main")
        (repo / "m.txt").write_text("m", encoding="utf-8")
        main1 = _commit(repo, "m1")
        _git(repo, "merge", "-q", "--no-ff", "-m", "mw", work1)
        _git(repo, "checkout", "-q", "work")
        _git(repo, "merge", "-q", "--no-ff", "-m", "wm", main1)
        with pytest.raises(ValueError, match="2 merge-bases"):
            verify.protected_base(repo)
        assert _verify_ledger(repo) == EXIT_INDETERMINATE

    def test_a_path_with_spaces_on_windows_works(self, tmp_path: Path) -> None:
        repo = tmp_path / "a repo with spaces"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "test@example.invalid")
        _git(repo, "config", "user.name", "Test")
        _git(repo, "config", "commit.gpgsign", "false")

        corpus = repo / "corpus with spaces"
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
                ]
            )
            == EXIT_OK
        )
        _base_commit(repo)
        assert (
            _verify_ledger(repo, path="corpus with spaces/sources.toml", corpus=corpus) == EXIT_OK
        )

    def test_a_manifest_that_disagrees_fails_closed(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _base_commit(repo)
        ledger = corpus / "sources.toml"
        ledger.write_bytes(ledger.read_bytes() + b"# extra\n")
        assert _verify_ledger(repo) == EXIT_FAIL

    def test_a_deleted_ledger_fails(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        _base_commit(repo)
        (corpus / "sources.toml").unlink()
        assert _verify_ledger(repo) == EXIT_FAIL

    def test_the_report_names_each_block(self, repo: Path, capsys) -> None:
        _add_pdf(repo)
        _base_commit(repo)
        capsys.readouterr()
        assert _verify_ledger(repo) == EXIT_OK
        out = capsys.readouterr().out
        assert "PASS block source:pdf:betz" in out

    def test_blocks_are_compared_by_identity_not_position(self, repo: Path) -> None:
        from c5t.verification.packs.paper.verify import parse_ledger_bytes

        blocks = parse_ledger_bytes(b'[[source]]\nid = "a"\n\n[[equation]]\nid = "a"\n')
        assert set(blocks) == {"source:a", "equation:a"}


class TestParseLedgerBytes:
    def test_a_duplicate_block_is_refused(self) -> None:
        from c5t.verification.packs.paper.verify import parse_ledger_bytes

        with pytest.raises(ValueError, match="duplicate block"):
            parse_ledger_bytes(b'[[source]]\nid = "a"\n\n[[source]]\nid = "a"\n')

    def test_a_block_without_an_id_is_refused(self) -> None:
        from c5t.verification.packs.paper.verify import parse_ledger_bytes

        with pytest.raises(ValueError, match="no string id"):
            parse_ledger_bytes(b"[[source]]\ntitle = 'x'\n")

    def test_invalid_toml_is_refused(self) -> None:
        from c5t.verification.packs.paper.verify import parse_ledger_bytes

        with pytest.raises(ValueError, match="not UTF-8 TOML"):
            parse_ledger_bytes(b"[[source]\n")

    def test_an_empty_ledger_is_an_empty_mapping(self) -> None:
        from c5t.verification.packs.paper.verify import parse_ledger_bytes

        assert parse_ledger_bytes(b"") == {}


class TestManifestStillGuards:
    def test_a_pdf_block_is_behind_the_manifest_too(self, repo: Path) -> None:
        corpus = _add_pdf(repo)
        store = SourceStore(corpus)
        before = store.path.read_bytes()
        store.append(
            SourceRecord(
                id="arxiv:1",
                kind="local_tex",
                title="Old",
                tex_sha256=sha256_bytes(b"t"),
                tex_path="papers/arxiv_1/main.tex",
                added_at="2026-01-01T00:00:00Z",
            )
        )
        assert store.path.read_bytes().startswith(before)
        assert (
            store.manifest_path.read_text(encoding="ascii").strip()
            == hashlib.sha256(store.path.read_bytes()).hexdigest()
        )
