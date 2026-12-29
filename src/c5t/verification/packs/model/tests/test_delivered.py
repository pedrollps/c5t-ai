"""A worker's Modelica file judged as delivered: hash lock first, then energy balance."""

from __future__ import annotations

import pytest

from c5t.verification.packs.model.delivered import delivered_model
from c5t.verification.packs.model.energy import check_energy
from c5t.verification.packs.model.hashing import sha256_file
from c5t.verification.packs.model.result import ModelRunError, Status
from c5t.verification.packs.model.tests.conftest import requires_omc

# A DC machine with its back-emf constant k_e and torque constant k_t as parameters: equal,
# it conserves energy; k_t larger than k_e, it makes energy (the study's task 4 failure).
MACHINE = """
model Converter
  parameter Real ke = 0.6;
  parameter Real kt = 0.6;
  Modelica.Electrical.Analog.Sources.ConstantVoltage supply(V=12);
  Modelica.Electrical.Analog.Basic.Resistor r(R=0.5);
  Modelica.Electrical.Analog.Basic.Ground g;
  Modelica.Electrical.Analog.Sources.SignalVoltage emf;
  Modelica.Mechanics.Rotational.Sources.Torque tq;
  Modelica.Mechanics.Rotational.Components.Inertia rotor(J=0.1, w(start=0, fixed=true));
  Modelica.Mechanics.Rotational.Components.Damper load(d=0.05);
  Modelica.Mechanics.Rotational.Components.Fixed fixed;
  Modelica.Blocks.Interfaces.RealOutput P_el(unit="W");
  Modelica.Blocks.Interfaces.RealOutput P_mech(unit="W");
equation
  connect(supply.p, r.p); connect(r.n, emf.p); connect(emf.n, supply.n); connect(supply.n, g.p);
  emf.v = ke * rotor.w;
  tq.tau = kt * emf.i;
  connect(tq.flange, rotor.flange_a);
  connect(rotor.flange_b, load.flange_a); connect(load.flange_b, fixed.flange);
  P_el = emf.v * emf.i;
  P_mech = tq.tau * rotor.w;
end Converter;
"""


def _request(file, kt: float | None = None) -> dict:
    text = MACHINE if kt is None else MACHINE.replace("kt = 0.6", f"kt = {kt}")
    file.write_text(text)
    return {
        "path": "modelica",
        "model": "Converter",
        "modelica_file": {
            "file": str(file),
            "sha256": sha256_file(file),
            "outputs": {"P_el": "W", "P_mech": "W"},
        },
        "solver": {"t_end": 5, "n_points": 501, "rtol": 1e-7},
        "terms": {"in": ["P_el"], "out": ["P_mech"], "stored": []},
        "rel_tol": 1e-3,
    }


def test_needs_file_hash_and_outputs(tmp_path) -> None:
    with pytest.raises(ValueError, match="sha256"):
        delivered_model("M", {"file": str(tmp_path), "outputs": {"y": "1"}})


def test_missing_file_is_an_input_error(tmp_path) -> None:
    spec = {"file": str(tmp_path / "none.mo"), "sha256": "0" * 64, "outputs": {"y": "1"}}
    with pytest.raises(ValueError, match="not found"):
        delivered_model("M", spec)


def test_changed_file_never_runs(tmp_path) -> None:
    file = tmp_path / "m.mo"
    req = _request(file)
    file.write_text(MACHINE + "\n// edited after the claim\n")
    with pytest.raises(ModelRunError, match="changed"):
        delivered_model("Converter", req["modelica_file"])
    assert check_energy(req).status == Status.FAIL


def test_locked_file_becomes_a_model(tmp_path) -> None:
    file = tmp_path / "m.mo"
    req = _request(file)
    model = delivered_model("Converter", req["modelica_file"])
    assert model.file == file and model.outputs == {"P_el": "W", "P_mech": "W"}


@requires_omc
def test_real_openmodelica_conserving_converter_passes(tmp_path) -> None:
    assert check_energy(_request(tmp_path / "m.mo")).status == Status.PASS


@requires_omc
def test_real_openmodelica_energy_making_converter_fails(tmp_path) -> None:
    got = check_energy(_request(tmp_path / "m.mo", kt=1.2))
    assert got.status == Status.FAIL
    assert got.evidence["balance"]["energy_out"] > got.evidence["balance"]["energy_in"]
