"""Check fit-local session reuse, trajectory isolation and unchanged judge decisions."""

from dataclasses import replace

import numpy as np
import pytest

from c5t.verification.packs.model.checks import check_reference
from c5t.verification.packs.model.library import MODELICA_MODELS
from c5t.verification.packs.model.modelica_path import default_session_factory, run_modelica
from c5t.verification.packs.model.result import ModelRunError
from c5t.verification.packs.model.reuse import FitCache
from c5t.verification.packs.model.solver import SolverSettings
from c5t.verification.packs.model.tests.conftest import FakeSession, fake_context, requires_omc

RC = MODELICA_MODELS["rc"]
GRID = SolverSettings(5.0)
CASE = {
    "model": "rc",
    "path": "modelica",
    "output": "v_c",
    "solver": {"t_end": 5.0},
    "reference": {"name": "rc_step_charge", "abs_tol": 1e-6},
}


def test_keys(tmp_path):
    src = tmp_path / "m.mo"
    src.write_bytes(RC.file.read_bytes())
    model = replace(RC, file=src)
    drive = tmp_path / "input"
    drive.write_bytes(b"1")
    version = ["a"]

    class Session(FakeSession):
        def version(self):
            return version[0]

    with FitCache(Session, runtime=frozenset({"V"}), resources=(drive,)) as cache:
        a = cache.run(model, {}, GRID)
        a.series["v_c"][:] = -1
        assert cache.run(model, {}, GRID).series["v_c"][-1] > 0
        cache.run(model, {"V": 2.0}, GRID)
        cache.run(model, {}, GRID.tightened())
        drive.write_bytes(b"2")
        cache.run(model, {}, GRID)
        assert (cache.loads, cache.runs, cache.hits) == (1, 4, 1)
        src.write_bytes(src.read_bytes().replace(b"equation", b'equation\n  assert(true, "ok");'))
        cache.run(model, {}, GRID)
        version[0] = "b"
        cache.run(model, {}, GRID)
        assert (cache.loads, cache.runs) == (3, 6)


@pytest.mark.parametrize("mode", ["error", "short", "nan"])
def test_bad_runs_never_hit(mode):
    class Broken(FakeSession):
        def solutions(self, names):
            data = super().solutions(names)
            if mode == "error":
                raise RuntimeError("failed")
            if mode == "short":
                return data[:, :-1]
            data[1, -1] = np.nan
            return data

    with FitCache(Broken, runtime=frozenset()) as cache:
        for _ in range(2):
            with pytest.raises(ModelRunError):
                cache.run(RC, {}, GRID)
        assert (cache.loads, cache.runs, cache.hits) == (2, 2, 0)


@pytest.mark.parametrize("scale", [1.0, 1.2])
def test_judge(scale):
    ctx = fake_context(scale)
    plain = check_reference(CASE, ctx)
    with FitCache(ctx.session_factory, runtime=frozenset()) as cache:
        cached = replace(ctx, fit_cache=cache)
        for _ in range(2):
            result = check_reference(CASE, cached)
            assert (result.status, result.reason) == (plain.status, plain.reason)
        assert cache.hits > 0


@pytest.mark.parametrize(
    "factory", [FakeSession, pytest.param(default_session_factory, marks=requires_omc)]
)
def test_equivalent(factory):
    with FitCache(factory, runtime=frozenset({"V"})) as cache:
        for volts in (2.0, 3.0, 2.0):
            p = {"V": volts}
            expected = run_modelica(RC, p, GRID, factory)
            actual = cache.run(RC, p, GRID)
            np.testing.assert_array_equal(actual.time, expected.time)
            np.testing.assert_allclose(
                actual.series["v_c"], expected.series["v_c"], rtol=1e-10, atol=1e-12
            )
        assert (cache.loads, cache.runs, cache.hits) == (1, 2, 1)
