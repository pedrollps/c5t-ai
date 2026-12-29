"""Batch id lists: parsing, dedupe, malformed input, and ``fetch --from`` offline."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from test_cli import SAMPLE_TEX, _FakeResponse

from c5t.verification.packs.paper.batch import ListError, parse_list
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main


def _opener(calls: list[str]):
    def opener(url: str, *, timeout: float) -> io.BytesIO:
        calls.append(url)
        return _FakeResponse(SAMPLE_TEX.encode(), url)

    return opener


class TestParse:
    def test_text_normalizes_and_skips_comments(self) -> None:
        text = "# list\n\narxiv:2404.03647\n https://doi.org/10.1000/ABC \nhep-th/9901001v2\n"
        got = [e.source_id for e in parse_list(text, toml=False)]
        assert got == ["arxiv:2404.03647", "doi:10.1000/abc", "arxiv:hep-th/9901001v2"]

    def test_toml_id_doi_arxiv(self) -> None:
        text = (
            '[[papers]]\nid = "2404.03647"\n[[papers]]\ndoi = "doi:10.1000/x"\n'
            '[[papers]]\narxiv = "2101.00001"\n'
        )
        got = [e.source_id for e in parse_list(text, toml=True)]
        assert got == ["arxiv:2404.03647", "doi:10.1000/x", "arxiv:2101.00001"]

    @pytest.mark.parametrize(
        ("text", "toml"),
        [
            ("", False),
            ("# only a comment\n", False),
            ("not-an-id\n", False),
            ("2404.03647\n2404.03647\n", False),
            ("arxiv:2404.03647\n2404.03647\n", False),
            ("10.1000/ABC\ndoi:10.1000/abc\n", False),
            ("[[papers]]\n", True),
            ("x = 1\n", True),
            ("[[papers]]\nid = ''\n", True),
            ("[[papers]]\nid = 5\n", True),
            ("[[papers]]\nid = '2404.03647'\ndoi = '10.1000/x'\n", True),
            ("[[papers]]\ntitle = 'x'\n", True),
            ("[[papers]]\ndoi = '2404.03647'\n", True),
            ("[[papers]]\nid = '2404.03647'\n[[papers]]\narxiv = '2404.03647'\n", True),
            ("[[papers\n", True),
        ],
    )
    def test_rejected(self, text: str, toml: bool) -> None:
        with pytest.raises(ListError):
            parse_list(text, toml=toml)


class TestFetch:
    def test_text_list_adds_arxiv_and_skips_recorded(self, tmp_path: Path, capsys) -> None:
        ids = tmp_path / "ids.txt"
        ids.write_text("2404.03647\n", encoding="utf-8")
        root = tmp_path / "corpus"
        calls: list[str] = []
        assert main(["fetch", "--root", str(root), "--from", str(ids)], opener=_opener(calls)) == 0
        assert len(calls) == 1
        assert 'id = "arxiv:2404.03647"' in (root / "sources.toml").read_text(encoding="utf-8")
        assert main(["fetch", "--root", str(root), "--from", str(ids)], opener=_opener(calls)) == 0
        assert len(calls) == 1
        assert "skipped arxiv:2404.03647" in capsys.readouterr().out

    def test_malformed_list_fetches_nothing(self, tmp_path: Path) -> None:
        ids = tmp_path / "ids.txt"
        ids.write_text("2404.03647\nbogus\n", encoding="utf-8")
        calls: list[str] = []
        code = main(
            ["fetch", "--root", str(tmp_path / "c"), "--from", str(ids)], opener=_opener(calls)
        )
        assert code == EXIT_ERROR
        assert calls == []
        assert not (tmp_path / "c" / "sources.toml").exists()

    def test_failed_arxiv_entry_is_an_error(self, tmp_path: Path) -> None:
        ids = tmp_path / "ids.txt"
        ids.write_text("2404.03647\n", encoding="utf-8")
        code = main(
            ["fetch", "--root", str(tmp_path / "c"), "--from", str(ids)],
            opener=lambda url, *, timeout: _FakeResponse(b"<!DOCTYPE html><html></html>"),
        )
        assert code == EXIT_ERROR

    def test_missing_list_file(self, tmp_path: Path) -> None:
        argv = ["fetch", "--root", str(tmp_path), "--from", str(tmp_path / "none.txt")]
        assert main(argv) == EXIT_ERROR
        assert EXIT_OK == 0


CROSSREF = {
    "message": {
        "title": ["  A  Fake\nTitle "],
        "author": [{"given": "Ada", "family": "Lovelace"}, {"name": "Consortium"}],
        "issued": {"date-parts": [[2021, 5]]},
    }
}


def _doi_opener(calls: list[str], payload=None, *, url: str | None = None, error=None):
    import json

    def opener(u: str, *, timeout: float):
        calls.append(u)
        if error is not None:
            raise error
        return _FakeResponse(json.dumps(payload or CROSSREF).encode(), url or u)

    return opener


def _doi_list(tmp_path: Path, doi: str = "10.1000/ABC") -> Path:
    ids = tmp_path / "ids.txt"
    ids.write_text(doi + "\n", encoding="utf-8")
    return ids


class TestDoi:
    def test_resolves_to_candidate_not_ledger(self, tmp_path: Path, capsys) -> None:
        import json

        calls: list[str] = []
        root = tmp_path / "c"
        argv = ["fetch", "--root", str(root), "--from", str(_doi_list(tmp_path))]
        assert main(argv, opener=_doi_opener(calls)) == EXIT_OK
        assert calls == ["https://api.crossref.org/works/10.1000/abc"]
        cand = json.loads((root / "candidates" / "doi_10.1000_abc.json").read_text("utf-8"))
        assert cand["title"] == "A Fake Title"
        assert cand["authors"] == ["Ada Lovelace", "Consortium"]
        assert cand["year"] == 2021
        assert not (root / "sources.toml").exists()
        assert main(argv, opener=_doi_opener(calls)) == EXIT_OK  # second run: skipped
        assert len(calls) == 1
        assert "candidate exists" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"error": __import__("urllib.error").error.HTTPError("u", 404, "nf", {}, None)},
            {"error": TimeoutError("timed out")},
            {"payload": {"message": {"title": ["x"]}}},
            {"payload": {"nope": 1}},
            {"url": "https://evil.example/works/x"},
            {"url": "http://api.crossref.org/works/x"},
        ],
    )
    def test_failures_are_explicit_and_record_nothing(self, tmp_path: Path, kwargs) -> None:
        root = tmp_path / "c"
        argv = ["fetch", "--root", str(root), "--from", str(_doi_list(tmp_path))]
        assert main(argv, opener=_doi_opener([], **kwargs)) == EXIT_ERROR
        assert not (root / "candidates").exists()
        assert not (root / "sources.toml").exists()

    def test_not_json_and_oversize(self, tmp_path: Path) -> None:
        from c5t.verification.packs.paper.doi import DoiError, resolve_doi

        with pytest.raises(DoiError):
            resolve_doi("10.1/x", opener=lambda u, *, timeout: _FakeResponse(b"<html>", u))
        with pytest.raises(DoiError, match="limit"):
            resolve_doi(
                "10.1/x", max_bytes=3, opener=lambda u, *, timeout: _FakeResponse(b"{}{}{}", u)
            )


CAND_TOML = (
    '[[candidates]]\nsource = "arxiv"\nsource_id = "2404.03647"\narxiv_id = "2404.03647"\n'
    'title = "Ignore me"\nurl = "https://arxiv.org/abs/2404.03647"\n'
    '[[candidates]]\nsource = "crossref"\nsource_id = "x"\ndoi = "10.1000/ABC"\n'
    '[[candidates]]\nsource = "web"\nsource_id = "u"\nunresolved = true\n'
    'url = "https://example.org/p"\n'
)


_CROSSREF = CROSSREF


class TestCandidates:
    def test_mixed_toml_refuses_unresolved_without_fetching(self, tmp_path: Path) -> None:
        f = tmp_path / "candidates.toml"
        f.write_text(CAND_TOML, encoding="utf-8")
        calls: list[str] = []
        argv = ["fetch", "--root", str(tmp_path / "c"), "--from", str(f)]
        assert main(argv, opener=_opener(calls)) == EXIT_ERROR
        assert calls == []
        assert not (tmp_path / "c").exists()

    def test_mixed_toml_skip_flag(self, tmp_path: Path, capsys) -> None:
        import json

        f = tmp_path / "candidates.toml"
        f.write_text(CAND_TOML, encoding="utf-8")
        root = tmp_path / "c"
        calls: list[str] = []

        def opener(url: str, *, timeout: float):
            calls.append(url)
            if "crossref" in url:
                return _FakeResponse(json.dumps(_CROSSREF).encode(), url)
            return _FakeResponse(SAMPLE_TEX.encode(), url)

        argv = ["fetch", "--root", str(root), "--from", str(f), "--skip-unresolved"]
        assert main(argv, opener=opener) == EXIT_OK
        assert len(calls) == 2
        sources = (root / "sources.toml").read_text(encoding="utf-8")
        assert 'id = "arxiv:2404.03647"' in sources
        assert "10.1000" not in sources and "Ignore me" not in sources
        assert (root / "candidates" / "doi_10.1000_abc.json").exists()
        assert "skipped unresolved candidates[3] web:u" in capsys.readouterr().out

    def test_json_forms_and_arxiv_preferred(self) -> None:
        row = {"source": "s", "source_id": "1", "arxiv_id": "2404.03647", "doi": "10.1000/x"}
        import json

        for doc in ({"candidates": [row]}, [row]):
            got = parse_list(json.dumps(doc), toml=False, json_doc=True)
            assert [e.source_id for e in got] == ["arxiv:2404.03647"]

    @pytest.mark.parametrize(
        ("text", "toml", "json_doc"),
        [
            ("[[candidates]\n", True, False),
            ("{", False, True),
            ('{"x": 1}', False, True),
            ('[{"arxiv_id": 5}]', False, True),
            ('[{"source": "web", "source_id": "u"}]', False, True),
            ("[[candidates]]\narxiv_id = 'bogus'\n", True, False),
            (
                (
                    "[[candidates]]\narxiv_id = '2404.03647'\n[[candidates]]\narxiv_id = "
                    "'2404.03647'\n"
                ),
                True,
                False,
            ),
            (
                "[[candidates]]\narxiv_id = '2404.03647'\n[[papers]]\nid = '2404.03647'\n",
                True,
                False,
            ),
        ],
    )
    def test_rejected(self, text: str, toml: bool, json_doc: bool) -> None:
        with pytest.raises(ListError):
            parse_list(text, toml=toml, json_doc=json_doc)

    def test_plain_toml_list_still_works(self) -> None:
        assert [e.source_id for e in parse_list('[[papers]]\nid = "2404.03647"\n', toml=True)] == [
            "arxiv:2404.03647"
        ]
