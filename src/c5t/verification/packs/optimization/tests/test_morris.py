"""optimization.morris: Morris on FX-MSD agrees with the analytic derivative; mutants fail."""

from __future__ import annotations

from dataclasses import replace

import pytest

from c5t.verification.packs.optimization import check_morris as module
from c5t.verification.packs.optimization import exact
from c5t.verification.packs.optimization.check_morris import check_morris
from c5t.verification.packs.optimization.morris_run import MorrisOptions
from c5t.verification.packs.optimization.problems import Output, SensitivityModel
from c5t.verification.packs.optimization.result import ModelRunError, Status, ToolMissingError


def linear_model(coeffs: dict[str, float]) -> SensitivityModel:
    """y = sum a_i x_i: Morris effects are exact, which pins SALib's convention."""
    output = Output(
        "y",
        "1",
        lambda p, s: sum(a * p[k] for k, a in coeffs.items()),
        lambda p: dict(coeffs),
    )
    defaults = {k: 2.0 for k in coeffs}
    return SensitivityModel("linear", defaults, {k: "1" for k in coeffs}, {"y": output})


def with_gradient(model: SensitivityModel, output: str, gradient) -> SensitivityModel:
    """Same model and simulation, but a (mutated) analytic gradient."""
    out = replace(model.outputs[output], gradient=gradient)
    return replace(model, outputs=model.outputs | {output: out})


@pytest.fixture(scope="module")
def overshoot_result():
    return check_morris({})


@pytest.mark.parametrize("output", ["overshoot", "t_peak"])
def test_msd_effects_match_analytic_derivative(output, overshoot_result):
    r = overshoot_result if output == "overshoot" else check_morris({"output": output})
    assert r.status is Status.PASS, r.reason
    assert r.value < 0.005
    assert [row["param"] for row in r.evidence["comparison"]] == ["m", "k", "d"]
    assert all(row["within"] for row in r.evidence["comparison_tightened"])


def test_evidence(overshoot_result):
    e = overshoot_result.evidence
    assert {t["name"] for t in e["tools"]} == {"SALib", "scipy"}
    assert e["morris_options"] == {"trajectories": 20, "levels": 4, "seed": 1, "resamples": 100}
    assert e["bounds"]["k"] == pytest.approx([99.5, 100.5])
    assert e["comparison"][1]["unit"] == "1/(N/m)"
    assert e["morris"]["evaluations"] == 80


def test_same_seed_same_bits(overshoot_result):
    assert check_morris({}).to_dict() == overshoot_result.to_dict()


def test_salib_effect_is_derivative_times_range():
    """Pins SALib's unscaled convention: for y = a.x, mu_i / range_i == a_i exactly."""
    coeffs = {"a": 3.0, "b": -0.5, "c": 0.0}
    model = linear_model(coeffs)
    r = check_morris({"model": "linear", "output": "y", "vary": list(coeffs)}, {"linear": model})
    assert r.status is Status.PASS, r.reason
    for row in r.evidence["comparison"]:
        assert row["estimate"] == pytest.approx(coeffs[row["param"]], abs=1e-12)


def _no_curvature_factor(p):
    """Mutant gradient: drops the (1 - zeta^2)^(-3/2) factor (1.5 % off at zeta = 0.1)."""
    zeta = exact.msd_zeta(p)
    return {k: v * (1 - zeta**2) ** 1.5 for k, v in exact.msd_overshoot_grad(p).items()}


def _sign_flip(p):
    return {k: -v for k, v in exact.msd_overshoot_grad(p).items()}


@pytest.mark.parametrize("gradient", [_no_curvature_factor, _sign_flip])
def test_mutant_derivatives_fail(msd, gradient):
    model = with_gradient(msd, "overshoot", gradient)
    r = check_morris({}, {"msd": model})
    assert r.status is Status.FAIL, r.reason


def test_mutant_damping_sign_in_simulation_fails(msd):
    def flipped(p, s):
        from c5t.verification.packs.optimization.systems import msd_release

        return msd_release(p["m"], p["k"], -p["d"], p["x0"], s).overshoot

    out = Output("overshoot", "1", flipped, exact.msd_overshoot_grad)
    model = SensitivityModel("msd", msd.defaults, msd.param_units, {"overshoot": out})
    assert check_morris({}, {"msd": model}).status is Status.FAIL


def test_wide_box_on_curved_output_is_indeterminate():
    out = Output("y", "1", lambda p, s: p["a"] ** 4, lambda p: {"a": 4 * p["a"] ** 3})
    model = SensitivityModel("quartic", {"a": 1.0}, {"a": "1"}, {"y": out})
    data = {"model": "quartic", "output": "y", "vary": ["a"], "box": {"rel": 0.45}}
    r = check_morris(data, {"quartic": model})
    assert r.status is Status.INDETERMINATE
    assert "too wide" in r.reason


def test_undefined_output_in_box_is_indeterminate():
    r = check_morris({"params": {"d": 19.99}, "box": {"rel": 0.01}})
    assert r.status is Status.INDETERMINATE
    assert "undefined" in r.reason


def test_verdict_changing_when_tightened_is_indeterminate():
    def sim(p, s):
        return (1.0 if s.rtol >= 1e-10 else 1.1) * p["a"]

    out = Output("y", "1", sim, lambda p: {"a": 1.0})
    model = SensitivityModel("unstable", {"a": 1.0}, {"a": "1"}, {"y": out})
    data = {"model": "unstable", "output": "y", "vary": ["a"]}
    r = check_morris(data, {"unstable": model})
    assert r.status is Status.INDETERMINATE
    assert "tightened" in r.reason


@pytest.mark.parametrize(
    "data",
    [
        {"model": "nope"},
        {"output": "nope"},
        {"vary": ["q"]},
        {"vary": ["d"], "params": {"d": 0}},
        {"params": {"c": 1}},
        {"box": {"rel": 0.7}},
        {"morris": {"levels": 3}},
        {"morris": {"order": 2}},
        {"agree": {"tol": 1}},
    ],
)
def test_bad_input_fails(data):
    r = check_morris(data)
    assert r.status is Status.FAIL
    assert r.reason.startswith("bad input")


def test_missing_tool_skipped_only_when_optional(monkeypatch):
    def missing(_name):
        raise ToolMissingError("SALib is not installed")

    monkeypatch.setattr(module, "tool", missing)
    assert check_morris({"optional": True}).status is Status.SKIPPED
    assert check_morris({}).status is Status.FAIL


def test_tightened_run_failure_is_indeterminate(monkeypatch):
    calls = []
    real = module._run

    def flaky(req, settings):
        calls.append(settings)
        if len(calls) > 1:
            raise ModelRunError("integration failed")
        return real(req, settings)

    monkeypatch.setattr(module, "_run", flaky)
    assert check_morris({}).status is Status.INDETERMINATE


def test_options_parse():
    assert MorrisOptions.from_dict({"trajectories": "10"}).trajectories == 10
