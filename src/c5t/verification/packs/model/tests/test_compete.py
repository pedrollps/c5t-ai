"""Exercise the table, fit, selection and export path with a deterministic session."""

import hashlib
import json
import re
from pathlib import Path

import numpy as np

from c5t.verification.packs.model.bench_arm import full_arm
from c5t.verification.packs.model.tests.conftest import FakeSession


class TableSession(FakeSession):
    def load(self, model_file, model_name, libraries):
        self.source = model_file.read_text()
        self.table = Path(json.loads(re.search(r'inputFile=("[^"]+")', self.source)[1]))

    def solutions(self, names):
        t, u = np.loadtxt(self.table, skiprows=2).T
        y = self.params["gain"] * u + self.params.get("bias", 0.0)
        return np.vstack((t, y))


def _case(tmp_path):
    x = np.linspace(0, 2, 120)
    train = tmp_path / "train.csv"
    np.savetxt(
        train,
        np.column_stack((np.arange(120) * 0.01, x, 2 * x - 0.2)),
        delimiter=",",
        header="time,u,y",
        comments="",
    )
    a = (
        "model BenchModel parameter Real gain=@gain@; equation y=gain*u; end BenchModel;",
        {"name": "plain", "prior": {"gain": 1.5}, "unit": "V"},
    )
    b = (
        "model BenchModel parameter Real gain=@gain@, bias=@bias@; "
        "equation y=gain*u+bias; end BenchModel;",
        {
            "name": "offset",
            "prior": {"gain": 1.5, "bias": 0.0},
            "signed_scales": {"bias": 1.0},
            "unit": "V",
        },
    )
    policy = {"dt": 0.01, "n_init": 2, "scale": 0.01, "lam": 0.01, "budget": 120}
    out = tmp_path / "out"

    return train, a, b, policy, out


def test_signed_tournament(tmp_path):
    train, a, b, policy, out = _case(tmp_path)

    class Agent:
        def propose(self, prompt):
            if "Read the transformed" in prompt:
                assert "bias suspected" in prompt
                return b
            return a

        def report(self, selection, checks):
            assert checks["conservation"]["status"] == "FAIL"
            return "Conservation failed."

    class Judge:
        def preview(self, proposal, free_run):
            assert free_run and proposal == a
            return {"finding": "bias suspected"}

        def verify(self, model, free_run):
            digest = hashlib.sha256(model).hexdigest()
            return {
                "fit": {"model_sha256": digest, "status": "INDETERMINATE"},
                "conservation": {"model_sha256": digest, "status": "FAIL"},
            }

    submission = full_arm(Agent(), Judge(), train, policy, out, TableSession)
    r = json.loads((out / "selection.json").read_text())
    assert submission["report"] == "Conservation failed."
    assert submission["validation_rmse"] == r["candidates"][1]["mean_rmse"]
    assert r["kept"] == "offset"
    assert abs(r["final_fit"]["values"]["bias"] + 0.2) < 0.01
    model = (out / "model.mo").read_bytes()
    assert b"@" not in model
    assert hashlib.sha256(model).hexdigest() == r["model_sha256"]
    assert json.loads((out / "selection.json").read_text()) == r


def test_probe(tmp_path):
    from c5t.verification.packs.model.bench_probe import probe

    class Rendered(TableSession):
        def solutions(self, names):
            if "gain" not in self.params:
                self.params["gain"] = float(re.search(r"gain=([^;]+);", self.source)[1])
            return super().solutions(names)

    train, a, _, policy, _ = _case(tmp_path)
    result = probe(train, *a, policy["dt"], {"gain": 2.0}, Rendered)
    assert result["max_abs_errors"] == [0.0] * 4
    assert result["reuse"] == {"loads": 1, "runs": 3, "hits": 1}


def test_prior_fit_saves_calls_without_changing_selection(tmp_path):
    from c5t.verification.packs.model.compete import compete

    train, a, b, policy, out = _case(tmp_path)
    cold = compete(train, [b, a], policy, out, TableSession)
    warm = compete(
        train, [b, a], policy, tmp_path / "reuse", TableSession, preview=lambda _: cold["final_fit"]
    )
    assert warm["preview_reused"] and not cold["preview_reused"]
    for key in ("candidates", "kept", "gain", "final_fit", "model_sha256"):
        assert cold[key] == warm[key]
    assert cold["work"]["offset"]["runs"] > warm["work"]["offset"]["runs"]
    assert cold["work"]["plain"] == warm["work"]["plain"]
    other = compete(
        train, [a, b], policy, tmp_path / "other", TableSession, preview=lambda _: 1 / 0
    )
    assert not other["preview_reused"] and other["kept"] == "offset"
