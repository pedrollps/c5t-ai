"""Tests for the circuit pack: ngspice .meas against hand values, KiCad DRC report reading."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest

from c5t.core.locked import sha256_file
from c5t.verification.packs.circuit import drc, spice
from c5t.verification.packs.circuit.cli import main
from c5t.verification.packs.circuit.result import Status

FIX = Path(__file__).parent / "fixtures"
NETLIST = FIX / "divider_rc.cir"
TAU = 1.5e-3  # Thevenin 5k + 10k, 100 nF
needs_ngspice = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice missing")


def _spice_input(**over) -> dict:
    data = {
        "netlist": NETLIST.name,
        "netlist_sha256": sha256_file(NETLIST),
        "reference": "hand calculation: Thevenin 2.5 V, 5 kOhm; tau = 15 kOhm x 100 nF",
        "expect": {
            "vout_final": {
                "value": 2.5 * (1 - math.exp(-7e-3 / TAU)),
                "rel_tol": 0.005,
                "unit": "V",
            },
            "t63": {"value": TAU * math.log(2.5 / (2.5 - 1.58)), "rel_tol": 0.01, "unit": "s"},
        },
    }
    data.update(over)
    return data


def test_parse_meas_reads_values_and_failures() -> None:
    found, failed = spice.parse_meas("vout = 2.47e+00\nt63 =   1.5e-03\nrise failed\n")
    assert found == {"vout": 2.47, "t63": 1.5e-3} and failed == ["rise"]


@needs_ngspice
def test_ngspice_matches_the_hand_calculation() -> None:
    result = spice.check(_spice_input(), FIX)
    assert result.status is Status.PASS, result.reason
    assert result.value < 0.005 and "ngspice" in result.evidence["tool"]


@needs_ngspice
def test_wrong_hand_value_fails_and_missing_meas_is_indeterminate() -> None:
    wrong = _spice_input(expect={"t63": {"value": 1.0e-3, "rel_tol": 0.01}})  # tau = R C mutant
    assert spice.check(wrong, FIX).status is Status.FAIL
    missing = _spice_input(expect={"nope": {"value": 1.0}})
    assert spice.check(missing, FIX).status is Status.INDETERMINATE
    no_ref = _spice_input(reference="")
    assert spice.check(no_ref, FIX).status is Status.INDETERMINATE  # it ran, nothing proved


def test_lock_and_missing_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    assert spice.check(_spice_input(netlist_sha256="sha256:" + "0" * 64), FIX).status is Status.FAIL
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("C5T_NGSPICE", raising=False)
    skipped = spice.check(_spice_input(), FIX)
    assert skipped.status is Status.SKIPPED and skipped.reason.startswith("tool_missing")


def _fake_kicad(tmp_path: Path, report: str, monkeypatch: pytest.MonkeyPatch) -> Path:
    from c5t.core.tests.fixture_tools import python_tool

    body = (Path(__file__).parent / "fake_kicad_cli.py").read_text("utf-8")
    exe = python_tool(tmp_path / "kicad-cli", body)
    monkeypatch.setenv("C5T_KICAD_CLI", str(exe))
    monkeypatch.setenv("FAKE_DRC_REPORT", str(FIX / report))
    board = tmp_path / "board.kicad_pcb"
    board.write_text("(kicad_pcb (version 20240108))\n")
    return board


def _drc_input(board: Path, **over) -> dict:
    data = {"board": board.name, "board_sha256": sha256_file(board), "reference": "board rules"}
    data.update(over)
    return data


def test_drc_clean_board_passes_with_warnings_allowed(tmp_path: Path, monkeypatch) -> None:
    board = _fake_kicad(tmp_path, "drc_clean.json", monkeypatch)
    result = drc.check(_drc_input(board), tmp_path)
    assert result.status is Status.PASS and result.evidence["counts"] == {"error": 0, "warning": 1}
    strict = drc.check(_drc_input(board, allow_warnings=False), tmp_path)
    assert strict.status is Status.FAIL
    argv = next(tmp_path.glob("**/drc.json.argv"), None)
    assert argv is None  # the temp folder is gone after the check


def test_drc_errors_fail_and_name_the_problems(tmp_path: Path, monkeypatch) -> None:
    board = _fake_kicad(tmp_path, "drc_errors.json", monkeypatch)
    result = drc.check(_drc_input(board), tmp_path)
    assert result.status is Status.FAIL and result.value == 3.0
    assert result.evidence["first"][0].startswith("error: Clearance violation")
    assert result.evidence["exit_code"] == 5
    assert "--schematic-parity" in drc.argv("k", board, tmp_path / "o", True)


def test_drc_lock_tool_missing_and_no_report(tmp_path: Path, monkeypatch) -> None:
    board = _fake_kicad(tmp_path, "drc_clean.json", monkeypatch)
    assert drc.check(_drc_input(board, board_sha256="0" * 64), tmp_path).status is Status.FAIL
    monkeypatch.setenv("FAKE_DRC_REPORT", str(tmp_path / "missing.json"))
    assert drc.check(_drc_input(board), tmp_path).status is Status.INDETERMINATE
    monkeypatch.delenv("C5T_KICAD_CLI")
    monkeypatch.setenv("PATH", "/nonexistent")
    assert drc.check(_drc_input(board), tmp_path).status is Status.SKIPPED


def test_cli(tmp_path: Path, capsys) -> None:
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"netlist": "x.cir", "expect": {}}))
    assert main(["circuit.spice_meas", "--input", str(inp)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "INDETERMINATE"
    assert main(["nope", "--input", str(inp)]) == 2
