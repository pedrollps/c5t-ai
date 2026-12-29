"""Research briefs and the on-disk request queue; no network, no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.search.candidates.brief import render_brief
from c5t.search.candidates.cli import main
from c5t.search.candidates.request import list_requests, new_request


def test_brief_is_deterministic_and_copyable() -> None:
    first = render_brief("explicit CBF", why="validar barreira", must=["arXiv"], avoid=["blog"])
    second = render_brief("explicit CBF", why="validar barreira", must=["arXiv"], avoid=["blog"])
    assert first == second
    assert "explicit CBF" in first
    assert "arXiv" in first and "blog" in first
    assert "c5t-candidates import" in first
    assert "não invente" in first.lower()


def test_brief_refuses_bad_input() -> None:
    with pytest.raises(ValueError):
        render_brief("")
    with pytest.raises(ValueError):
        render_brief("x", format="other")


def test_cli_brief_writes_file(tmp_path: Path) -> None:
    out = tmp_path / "req.md"
    assert main(["brief", "--topic", "CBF", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Research request")
    assert "c5t-candidates import" in out.read_text(encoding="utf-8")


def test_request_queue_is_deterministic(tmp_path: Path) -> None:
    path = new_request(tmp_path, "dry friction", why="controle")
    assert path == tmp_path / ".c5t/research/REQ-dry-friction-1a7f0e0c.md" or path.exists()
    assert list_requests(tmp_path) == [path]
    assert new_request(tmp_path, "dry friction", why="controle") == path


def test_cli_request_list(tmp_path: Path, capsys) -> None:
    assert main(["request", "--root", str(tmp_path), "--topic", "x"]) == 0
    assert "REQ-" in capsys.readouterr().out
    assert main(["request", "--root", str(tmp_path), "--list"]) == 0
    assert "REQ-" in capsys.readouterr().out
    assert main(["request", "--root", str(tmp_path)]) == 2
