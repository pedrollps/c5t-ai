"""Tests for the model command line: from a file, from stdin, bad input."""

from __future__ import annotations

import io
import json

import pytest

from c5t.verification.packs.model import cli


def _run(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = cli.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


def test_reference_check_from_file(tmp_path, capsys) -> None:
    data = {
        "path": "python",
        "model": "rc",
        "solver": {"t_end": 5.0},
        "output": "v_c",
        "reference": {"name": "rc_step_charge", "abs_tol": 1e-6},
    }
    path = tmp_path / "in.json"
    path.write_text(json.dumps(data))
    code, out, _ = _run(capsys, ["model.reference", "--input", str(path)])
    assert code == 0
    assert json.loads(out)["status"] == "PASS"


def test_reads_stdin(monkeypatch, capsys) -> None:
    data = {"path": "python", "model": "msd", "solver": {"t_end": 1.0}, "output": "x"}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(data)))
    code, out, _ = _run(capsys, ["model.reference", "--input", "-"])
    assert code == 0
    assert json.loads(out)["status"] == "INDETERMINATE"


def test_unknown_check_exits_2(tmp_path, capsys) -> None:
    path = tmp_path / "in.json"
    path.write_text("{}")
    code, _, err = _run(capsys, ["model.nope", "--input", str(path)])
    assert code == 2
    assert "unknown check" in err


@pytest.mark.parametrize("text", ["not json", "[1, 2]"])
def test_invalid_input_exits_2(tmp_path, capsys, text: str) -> None:
    path = tmp_path / "in.json"
    path.write_text(text)
    code, _, err = _run(capsys, ["model.reference", "--input", str(path)])
    assert code == 2
    assert "cannot read input" in err
