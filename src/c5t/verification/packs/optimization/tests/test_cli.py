"""Command line: JSON in, one JSON object out, bit-exact with the seed variables set."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from c5t.verification.packs.optimization.cli import main

ENV = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONHASHSEED": "0"}


def _run_twice(check: str, payload: dict) -> tuple[bytes, bytes]:
    """Two separate processes started together, so the repeat costs no extra wall time."""
    env = os.environ | ENV
    cmd = [sys.executable, "-m", "c5t.verification.packs.optimization.cli", check, "--input", "-"]
    procs = [
        subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
        )
        for _ in range(2)
    ]
    outs = []
    for proc in procs:
        out, err = proc.communicate(json.dumps(payload).encode())
        assert proc.returncode == 0, err.decode()
        outs.append(out)
    return outs[0], outs[1]


@pytest.mark.parametrize(
    ("check", "payload"),
    [("optimization.cma", {}), ("optimization.morris", {"morris": {"trajectories": 6}})],
)
def test_repeat_is_bit_exact(check, payload):
    first, second = _run_twice(check, payload)
    assert first == second
    result = json.loads(first)
    assert set(result) == {"value", "unit", "status", "evidence", "reason"}
    assert result["evidence"]["determinism"]["all_set"] is True


def test_file_input(tmp_path, capsys):
    path = tmp_path / "in.json"
    path.write_text(json.dumps({"claim": {"value": 0.3}}), encoding="utf-8")
    assert main(["optimization.cma", "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_unknown_check_exits_2(capsys):
    assert main(["optimization.nope", "--input", "-"]) == 2
    assert "unknown check" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["[1, 2]", "{not json"])
def test_bad_json_exits_2(tmp_path, text):
    path = tmp_path / "in.json"
    path.write_text(text, encoding="utf-8")
    assert main(["optimization.cma", "--input", str(path)]) == 2


def test_missing_file_exits_2(tmp_path):
    assert main(["optimization.cma", "--input", str(tmp_path / "none.json")]) == 2
