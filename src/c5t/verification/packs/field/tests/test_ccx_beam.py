"""field.ccx_beam: CalculiX's cantilever against Timoshenko's closed form, with a mesh check."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.packs.field import ccx_beam
from c5t.verification.packs.field.checks import CHECKS

FX = Path(__file__).resolve().parents[1] / "fixtures" / "fx_ccx" / "beam.json"
BEAM = json.loads(FX.read_text("utf-8"))


def test_closed_form_and_deck() -> None:
    beam = {k: BEAM[k] for k in ("length", "width", "height", "E", "nu", "load")}
    assert ccx_beam.reference(beam) == pytest.approx(4.0312e-4, rel=1e-4)
    text = ccx_beam.deck(beam, (2, 1, 1))
    assert "*ELEMENT, TYPE=C3D8I" in text and "*NSET, NSET=TIP" in text
    tip_loads = [
        float(line.split(",")[2])
        for line in text.split("*CLOAD")[1].splitlines()
        if line.count(",") == 2
    ]
    assert sum(tip_loads) == pytest.approx(-1000.0)


def test_cantilever_passes_against_the_closed_form() -> None:
    if ccx_beam.shutil.which("ccx") is None:
        pytest.skip("CalculiX is not installed here")
    result = CHECKS["field.ccx_beam"](BEAM, FX.parent)
    assert result.status.value == "PASS", result.reason
    assert result.evidence["reference"]["kind"] == "closed_form"
    tight = CHECKS["field.ccx_beam"](BEAM | {"tolerance": 0.001, "mesh": [4, 1, 1]}, FX.parent)
    assert tight.status.value == "FAIL"


def test_how_ccx_is_started(monkeypatch) -> None:
    monkeypatch.setenv("C5T_CCX", "wsl -d Ubuntu -e ccx")
    assert ccx_beam.ccx_command() == ("wsl", "-d", "Ubuntu", "-e", "ccx")
    monkeypatch.delenv("C5T_CCX")
    monkeypatch.setattr(ccx_beam.shutil, "which", lambda n: "C:/wsl.exe" if n == "wsl" else None)

    class Probe:
        returncode = 0

    monkeypatch.setattr(ccx_beam.subprocess, "run", lambda *a, **k: Probe())
    assert ccx_beam.ccx_command() == ("C:/wsl.exe", "-e", "ccx")
    Probe.returncode = 1
    with pytest.raises(ccx_beam.ToolMissingError, match="WSL"):
        ccx_beam.ccx_command()


def test_missing_ccx_and_bad_input(monkeypatch) -> None:
    monkeypatch.delenv("C5T_CCX", raising=False)
    monkeypatch.setattr(ccx_beam.shutil, "which", lambda _name: None)
    assert CHECKS["field.ccx_beam"](BEAM | {"optional": True}, FX.parent).status.value == "SKIPPED"
    assert CHECKS["field.ccx_beam"](BEAM, FX.parent).reason.startswith("tool_missing")
    for bad in ({"length": 1}, BEAM | {"nu": 0.6}, BEAM | {"mesh": [1, 1]}):
        assert CHECKS["field.ccx_beam"](bad, FX.parent).reason.startswith("input error")


def test_solver_failures(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("C5T_CCX", raising=False)
    monkeypatch.setattr(ccx_beam.shutil, "which", lambda _name: "ccx")

    class Done:
        returncode, stdout, cap = 1, "boom", ""

    monkeypatch.setattr(ccx_beam.caps, "run", lambda *a, **k: Done())
    assert "did not solve" in CHECKS["field.ccx_beam"](BEAM, FX.parent).reason

    def silent(kind, argv, cwd, **_k):
        (Path(cwd) / "beam.dat").write_text("no rows here\n")
        Done.returncode = 0
        return Done()

    monkeypatch.setattr(ccx_beam.caps, "run", silent)
    assert "no tip displacements" in CHECKS["field.ccx_beam"](BEAM, FX.parent).reason


def test_a_cap_stop_is_no_verdict(monkeypatch) -> None:
    monkeypatch.delenv("C5T_CCX", raising=False)
    monkeypatch.setattr(ccx_beam.shutil, "which", lambda _name: "ccx")

    class Stopped:
        returncode, stdout, cap = (
            -9,
            "",
            "memory cap: stopped at the memory cap of 4294967296 bytes",
        )

    monkeypatch.setattr(ccx_beam.caps, "run", lambda *a, **k: Stopped())
    got = CHECKS["field.ccx_beam"](BEAM, FX.parent)
    assert got.status.value == "INDETERMINATE" and "memory cap" in got.reason
