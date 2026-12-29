"""Tests the shared pack command line: usage errors exit 2, a result prints as one JSON line."""

from __future__ import annotations

import json
from dataclasses import dataclass

from c5t.core import check_cli


@dataclass
class _Result:
    value: object

    def to_dict(self) -> dict:
        return {"value": self.value}


def _run(check_id: str, data: dict, base: object) -> _Result:
    return _Result([check_id, data["x"], str(base)])


def test_prints_the_result_and_exits_zero(tmp_path, capsys) -> None:
    path = tmp_path / "in.json"
    path.write_text(json.dumps({"x": 1}))
    assert check_cli.main("p", None, ["a.b"], _run, ["a.b", "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"value": ["a.b", 1, str(tmp_path)]}


def test_unknown_check_exits_two(capsys) -> None:
    assert check_cli.main("p", None, ["a.b"], _run, ["a.c", "--input", "-"]) == 2
    assert "known: ['a.b']" in capsys.readouterr().err


def test_unreadable_input_exits_two(tmp_path, capsys) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert check_cli.main("p", None, ["a.b"], _run, ["a.b", "--input", str(bad)]) == 2
    assert check_cli.main("p", None, ["a.b"], _run, ["a.b", "--input", str(tmp_path / "x")]) == 2
    assert capsys.readouterr().err.count("cannot read input") == 2
