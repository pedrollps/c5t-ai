"""Tests for the search check: merging, sources, errors reported, blocked hosts."""

import json
from pathlib import Path

import pytest

from c5t.search.sources import check, cli
from c5t.search.sources.hosts import HostNotAllowedError
from c5t.search.sources.result import OracleResult
from c5t.search.sources.tests.conftest import FIXTURES


def _find(tmp_path: Path, fetchers, **extra):
    data = {
        "query": "pendulum period",
        "limit": 5,
        "sources_toml": str(FIXTURES / "sources.toml"),
        "out": str(tmp_path / "candidates.toml"),
    } | extra
    return check.run("search.find", data, fetchers)


def test_find_merges_drops_locked_and_writes(tmp_path, raw_fetchers):
    result = _find(tmp_path, raw_fetchers)
    assert result.status == "INDETERMINATE"
    assert result.reason == check.NO_VERDICT
    ev = result.evidence
    assert ev["already_locked"] == ["doi:10.5555/locked.source.1999"]
    assert ev["new"] == [
        "arxiv:physics/0101001",
        "doi:10.5555/damped.pendulum.2019",
        "doi:10.5555/pendulum.2024",
    ]
    assert result.value == 3 and result.unit == "1"
    assert {k: v["status"] for k, v in ev["sources"].items()} == {
        "arxiv": "ok",
        "crossref": "ok",
        "openalex": "ok",
    }
    text = (tmp_path / "candidates.toml").read_text("utf-8")
    assert 'found_by = ["arxiv", "crossref", "openalex"]' in text
    assert len(ev["candidates_sha256"]) == 64
    assert ev["libraries"]["arxiv"] != "not installed"


def test_find_with_semantic_scholar(tmp_path, raw_fetchers):
    result = _find(tmp_path, raw_fetchers, sources=["semantic_scholar", "crossref"])
    assert result.value == 2
    assert "s2:fedcba9876543210fedcba9876543210fedcba98" in result.evidence["new"]


def test_source_error_is_reported_not_hidden(tmp_path, raw_fetchers):
    def broken(_q, _n):
        raise TimeoutError("crossref slow")

    result = _find(tmp_path, raw_fetchers | {"crossref": broken})
    assert result.status == "INDETERMINATE"
    assert "some sources did not answer" in result.reason
    assert result.evidence["sources"]["crossref"] == {
        "status": "error",
        "error": "TimeoutError: crossref slow",
    }


def test_missing_libraries_give_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "library_installed", lambda _name: False)
    result = _find(tmp_path, {}, sources=["semantic_scholar"])
    assert result.status == "SKIPPED"
    assert result.reason == "tool_missing: semanticscholar"


def test_blocked_host_is_fail(tmp_path):
    def blocked(_q, _n):
        raise HostNotAllowedError("API host not allowed: 'https://evil.test'")

    result = _find(tmp_path, {"arxiv": blocked}, sources=["arxiv"])
    assert result.status == "FAIL"
    assert result.reason.startswith("host_not_allowed")


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"query": "  "},
        {"query": "q", "sources": []},
        {"query": "q", "sources": ["google"]},
        {"query": "q", "sources": [{"x": 1}]},
        {"query": "q", "limit": 0},
        {"query": "q", "limit": True},
        {"query": "q", "limit": 51},
        {"query": "q", "out": 5},
    ],
)
def test_bad_input_is_fail(data):
    result = check.run("search.find", data, {})
    assert result.status == "FAIL"
    assert result.reason.startswith("bad_input")


def test_bad_sources_toml_is_fail(tmp_path, raw_fetchers):
    bad = tmp_path / "sources.toml"
    bad.write_text("not = = toml", encoding="utf-8")
    result = _find(tmp_path, raw_fetchers, sources_toml=str(bad))
    assert result.status == "FAIL"


def test_unknown_check_and_never_pass():
    assert check.run("search.verdict", {}).status == "FAIL"
    with pytest.raises(ValueError, match="never returns PASS"):
        OracleResult(1, "1", "PASS", "found it")
    with pytest.raises(ValueError, match="SKIPPED needs"):
        OracleResult(0, "1", "SKIPPED", "felt like it")


def test_dedupe_check(tmp_path, raw_fetchers):
    _find(tmp_path, raw_fetchers, sources_toml=None)
    first = tmp_path / "candidates.toml"
    assert "locked.source.1999" in first.read_text("utf-8")
    result = check.run(
        "search.dedupe",
        {
            "candidates": str(first),
            "sources_toml": str(FIXTURES / "sources.toml"),
            "out": str(tmp_path / "deduped.toml"),
        },
    )
    assert result.status == "INDETERMINATE"
    assert result.evidence["already_locked"] == ["doi:10.5555/locked.source.1999"]
    assert check.run("search.dedupe", {"candidates": str(tmp_path / "no.toml")}).status == "FAIL"
    garbage = tmp_path / "garbage.toml"
    garbage.write_text(
        'schema = "c5t.search.candidates/1"\n[[candidate]]\nbogus = 1\n', encoding="utf-8"
    )
    assert check.run("search.dedupe", {"candidates": str(garbage)}).status == "FAIL"


def test_cli_check_reads_json_and_prints_result(tmp_path, capsys, monkeypatch, raw_fetchers):
    monkeypatch.setattr(
        check,
        "find",
        lambda data, fetchers=None: check.OracleResult(
            0, "1", "INDETERMINATE", check.NO_VERDICT, {"query": data["query"]}
        ),
    )
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"query": "pendulum"}), encoding="utf-8")
    assert cli.main(["check", "search.find", "--input", str(inp)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"value", "unit", "status", "evidence", "reason"}
    assert out["evidence"] == {"query": "pendulum"}


def test_cli_find_offline_reports_errors(tmp_path, capsys):
    code = cli.main(["find", "pendulum", "--source", "crossref", "--out", str(tmp_path / "c.toml")])
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["status"] == "INDETERMINATE"
    assert out["evidence"]["sources"]["crossref"]["status"] == "error"


def test_cli_bad_input_file(tmp_path, capsys):
    inp = tmp_path / "in.json"
    inp.write_text("[1, 2]", encoding="utf-8")
    assert cli.main(["check", "search.find", "--input", str(inp)]) == 2
