"""Verify training-only replay, source identity and separate fold calibrations."""

import numpy as np
import pytest

from c5t.verification.checkrun.replay_training import refit, replay


class Session:
    def __init__(self, root):
        self.root = root

    def load(self, *args):
        pass

    def set_parameters(self, p):
        self.params = p

    def set_options(self, s):
        self.options = s

    def simulate(self):
        pass

    def version(self):
        return "fixture"

    def solutions(self, names):
        stop = self.options["stopTime"]
        t = np.linspace(0, stop, round(stop / self.options["stepSize"]) + 1)
        return np.vstack((t, t * self.params.get("a", 1) + self.params["y0"]))


def test_replay(tmp_path):
    t = np.arange(600) * 0.01
    path = tmp_path / "record.csv"
    np.savetxt(path, np.column_stack((t, t, t)), delimiter=",", header="time,u,y", comments="")
    policy = dict(unit="m", dt=0.01, scale=0.01, lam=0.01, budget=60)
    r = replay(
        "emps-c5t-r2", b"model BenchModel equation y=time; end BenchModel;", path, policy, Session
    )
    assert "folds" not in r
    spec = dict(name="test", prior={"a": 1.1}, source_sha256=r["source_sha256"], unit="m")
    cv = refit(r, "parameter Real a=@a@; equation y=a*time;", spec, path, policy, Session)
    assert len(cv["folds"]) == 3 and cv["mean_rmse"] < 0.01
    path.write_text("changed")
    with pytest.raises(ValueError):
        refit(r, "", spec, path, policy, Session)
