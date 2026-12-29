"""CLI tests: ``add`` from a local file and from a fake e-print, then ``list``.

No network: ``--arxiv`` goes through the injectable opener, so the whole suite
runs offline and without patching anything.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest

from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main

BS = chr(92)

SAMPLE_TEX = chr(10).join(
    [
        BS + "documentclass{article}",
        BS + "title{A Control Study}",
        BS + "begin{document}",
        BS + "begin{equation}" + BS + "label{eq:control}",
        "E = mc^2",
        BS + "end{equation}",
        BS + "begin{equation}" + BS + "label{eq:fisica}",
        "F = ma",
        BS + "end{equation}",
        BS + "end{document}",
        "",
    ]
)


class _FakeResponse(io.BytesIO):
    """A response stub: bytes plus the final URL the transport must verify."""

    def __init__(self, payload: bytes, url: str = "https://arxiv.org/e-print/2404.03647") -> None:
        super().__init__(payload)
        self._url = url

    def geturl(self) -> str:
        return self._url

    def close(self) -> None:
        super().close()


class TestAddLocal:
    def test_add_copies_the_tex_and_records_it(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.tex"
        source.write_text(SAMPLE_TEX, encoding="utf-8")
        root = tmp_path / "corpus"

        assert (
            main(["add", "--root", str(root), "--id", "arxiv:2404.03647", "--tex", str(source)])
            == EXIT_OK
        )

        stored = root / "papers" / "arxiv_2404.03647" / "main.tex"
        with stored.open(encoding="utf-8", newline="") as handle:
            assert handle.read() == SAMPLE_TEX
        ledger = (root / "sources.toml").read_text(encoding="utf-8")
        assert 'id = "arxiv:2404.03647"' in ledger
        assert 'kind = "local_tex"' in ledger
        assert 'title = "A Control Study"' in ledger
        assert 'labels = ["eq:control", "eq:fisica"]' in ledger

    def test_add_uses_the_given_title_over_the_tex_one(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.tex"
        source.write_text(SAMPLE_TEX, encoding="utf-8")
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "x:1", "--tex", str(source), "--title", "Chosen"])
        assert 'title = "Chosen"' in (root / "sources.toml").read_text(encoding="utf-8")

    def test_missing_tex_file_is_an_error(self, tmp_path: Path) -> None:
        code = main(
            [
                "add",
                "--root",
                str(tmp_path / "c"),
                "--id",
                "x:1",
                "--tex",
                str(tmp_path / "nope.tex"),
            ]
        )
        assert code == EXIT_ERROR
        assert not (tmp_path / "c" / "sources.toml").exists()

    def test_duplicate_id_is_an_error_and_changes_nothing(self, tmp_path: Path) -> None:
        source = tmp_path / "paper.tex"
        source.write_text(SAMPLE_TEX, encoding="utf-8")
        root = tmp_path / "corpus"
        argv = ["add", "--root", str(root), "--id", "x:1", "--tex", str(source)]
        assert main(argv) == EXIT_OK
        before = (root / "sources.toml").read_text(encoding="utf-8")
        assert main(argv) == EXIT_ERROR
        assert (root / "sources.toml").read_text(encoding="utf-8") == before

    def test_both_tex_and_arxiv_is_an_error(self, tmp_path: Path) -> None:
        assert (
            main(
                [
                    "add",
                    "--root",
                    str(tmp_path),
                    "--id",
                    "x:1",
                    "--tex",
                    "a.tex",
                    "--arxiv",
                    "2404.03647",
                ]
            )
            == EXIT_ERROR
        )

    def test_neither_tex_nor_arxiv_is_an_error(self, tmp_path: Path) -> None:
        assert main(["add", "--root", str(tmp_path), "--id", "x:1"]) == EXIT_ERROR


class TestAddArxiv:
    def test_arxiv_add_uses_the_opener_and_records_arxiv_kind(self, tmp_path: Path, capsys) -> None:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            data = SAMPLE_TEX.encode()
            info = tarfile.TarInfo(name="main.tex")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))

        code = main(
            ["add", "--root", str(tmp_path), "--id", "arxiv:2404.03647", "--arxiv", "2404.03647"],
            opener=lambda url, *, timeout: _FakeResponse(buffer.getvalue()),
        )
        assert code == EXIT_OK
        ledger = (tmp_path / "sources.toml").read_text(encoding="utf-8")
        assert 'kind = "arxiv"' in ledger
        assert 'title = "A Control Study"' in ledger
        assert "member: main.tex" in capsys.readouterr().out

    def test_html_e_print_is_an_error_and_writes_nothing(self, tmp_path: Path) -> None:
        code = main(
            ["add", "--root", str(tmp_path), "--id", "arxiv:9", "--arxiv", "9"],
            opener=lambda url, *, timeout: _FakeResponse(b"<!DOCTYPE html><html></html>"),
        )
        assert code == EXIT_ERROR
        assert not (tmp_path / "sources.toml").exists()


class TestList:
    def test_list_prints_id_title_and_labels(self, tmp_path: Path, capsys) -> None:
        source = tmp_path / "paper.tex"
        source.write_text(SAMPLE_TEX, encoding="utf-8")
        root = tmp_path / "corpus"
        main(["add", "--root", str(root), "--id", "arxiv:1", "--tex", str(source)])
        capsys.readouterr()

        assert main(["list", "--root", str(root)]) == EXIT_OK
        out = capsys.readouterr().out
        assert "arxiv:1" in out
        assert "A Control Study" in out
        assert "eq:control" in out
        assert "total: 1 source(s)" in out

    def test_list_of_an_empty_root_exits_zero(self, tmp_path: Path, capsys) -> None:
        assert main(["list", "--root", str(tmp_path / "empty")]) == EXIT_OK
        assert "no sources" in capsys.readouterr().out

    def test_list_order_follows_the_ledger(self, tmp_path: Path, capsys) -> None:
        source = tmp_path / "paper.tex"
        source.write_text(SAMPLE_TEX, encoding="utf-8")
        root = tmp_path / "corpus"
        main(
            [
                "add",
                "--root",
                str(root),
                "--id",
                "arxiv:2",
                "--tex",
                str(source),
                "--title",
                "Second",
            ]
        )
        main(
            [
                "add",
                "--root",
                str(root),
                "--id",
                "arxiv:1",
                "--tex",
                str(source),
                "--title",
                "First",
            ]
        )
        capsys.readouterr()
        main(["list", "--root", str(root)])
        out = capsys.readouterr().out
        assert out.index("arxiv:2") < out.index("arxiv:1")


def test_cli_rejects_an_unknown_command() -> None:
    with pytest.raises(SystemExit):
        main(["nope"])
