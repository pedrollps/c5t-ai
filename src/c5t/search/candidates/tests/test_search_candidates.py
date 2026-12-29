"""Candidate schema, seed parsing and dedupe; never touches the network."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from c5t.search.candidates import Candidate, CandidateError, dedupe, parse_candidates, to_json


def test_toml_candidates_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "candidates.toml"
    path.write_text(
        """[[candidates]]
source = "arxiv"
source_id = "2404.03647"
arxiv_id = "2404.03647"
title = "A paper"
authors = ["A"]
year = 2026
url = "https://arxiv.org/abs/2404.03647"
rank = 1
query = "q"
retrieved_at = "2026-12-09T00:00:00Z"
""",
        encoding="utf-8",
    )
    got = parse_candidates(path)
    assert got[0].arxiv_id == "2404.03647"
    assert json.loads(to_json(got))[0]["title"] == "A paper"


def test_json_list_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    path.write_text(
        json.dumps([{"source": "doi", "source_id": "10.1000/xyz123", "doi": "10.1000/xyz123"}]),
        encoding="utf-8",
    )
    assert parse_candidates(path)[0].doi == "10.1000/xyz123"


def test_text_seeds_are_inferred(tmp_path: Path) -> None:
    path = tmp_path / "seeds.txt"
    path.write_text("# comment\narxiv:2404.03647\ndoi:10.1000/xyz\n2504.16074\n", encoding="utf-8")
    got = parse_candidates(path)
    assert [c.source for c in got] == ["arxiv", "doi", "arxiv"]


def test_bad_candidate_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "c.toml"
    path.write_text(
        '[[candidates]]\nsource = "arxiv"\nsource_id = "x"\nrank = 0\n', encoding="utf-8"
    )
    with pytest.raises(CandidateError, match="rank"):
        parse_candidates(path)


def test_doi_dedupe_is_case_insensitive_and_keeps_lower_rank() -> None:
    low = Candidate("doi", "a", doi="10.1000/X", rank=2)
    high = Candidate("doi", "b", doi="10.1000/x", rank=1)
    assert dedupe([low, high]) == [high]


def test_arxiv_and_source_fallbacks_dedupe() -> None:
    assert (
        len(
            dedupe(
                [
                    Candidate("arxiv", "1", arxiv_id="2404.03647"),
                    Candidate("x", "2", arxiv_id="2404.03647"),
                ]
            )
        )
        == 1
    )
    assert len(dedupe([Candidate("a", "1"), Candidate("a", "1")])) == 1


def test_order_is_stable_and_rank_is_kept() -> None:
    a = Candidate("arxiv", "a", arxiv_id="2404.00001", rank=2)
    b = Candidate("arxiv", "b", arxiv_id="2404.00002", rank=1)
    assert dedupe([a, b]) == [a, b]


def test_invalid_url_and_year(tmp_path: Path) -> None:
    bad_url = tmp_path / "url.json"
    bad_url.write_text(
        json.dumps([{"source": "arxiv", "source_id": "x", "url": "http://x"}]), encoding="utf-8"
    )
    with pytest.raises(CandidateError, match="https"):
        parse_candidates(bad_url)
    bad_year = tmp_path / "year.json"
    bad_year.write_text(
        json.dumps([{"source": "arxiv", "source_id": "x", "year": True}]), encoding="utf-8"
    )
    with pytest.raises(CandidateError, match="year"):
        parse_candidates(bad_year)


def test_missing_source_id_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    path.write_text(json.dumps([{"source": "arxiv", "source_id": ""}]), encoding="utf-8")
    with pytest.raises(CandidateError, match="source_id"):
        parse_candidates(path)


def test_package_has_no_tcb_imports() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "c5t.search.candidates"
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        assert not names & {
            "c5t",
            "c5t.verification.packs.common",
            "c5t.verification.packs.paper",
            "c5t.verification.packs.phys",
            "c5t.verification.packs.control",
        }


def test_arxiv_url_version_normalizes_for_dedupe() -> None:
    first = Candidate("arxiv", "a", arxiv_id="2404.03647v2")
    second = Candidate("arxiv", "b", arxiv_id="https://arxiv.org/abs/2404.03647")
    third = Candidate("arxiv", "c", arxiv_id="arxiv.org/pdf/2404.03647.pdf")
    got = dedupe([first, second, third])
    assert len(got) == 1
    assert got[0].arxiv_id == "2404.03647"


def test_doi_prefix_and_case_normalize_for_dedupe() -> None:
    a = Candidate("doi", "a", doi="https://doi.org/10.1000/XYZ")
    b = Candidate("doi", "b", doi="doi:10.1000/xyz")
    assert len(dedupe([a, b])) == 1
    assert dedupe([a, b])[0].doi == "10.1000/xyz"


def test_seed_urls_normalize() -> None:
    # parsing is separate from construction; exercise the public path
    import tempfile

    with tempfile.TemporaryDirectory() as raw:
        seed = Path(raw) / "s.txt"
        seed.write_text(
            "https://arxiv.org/abs/2404.03647v3\nhttps://doi.org/10.1000/XYZ\n", encoding="utf-8"
        )
        got = parse_candidates(seed)
        assert got[0].arxiv_id == "2404.03647"
        assert got[1].doi == "10.1000/xyz"
