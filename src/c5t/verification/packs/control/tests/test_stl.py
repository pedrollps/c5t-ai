"""STL robustness against analytic step responses, judged by the isolated rtamt oracle."""

from __future__ import annotations

import json
import os
import sys
import textwrap

import numpy as np
import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.control import STL_CHECK_ID, STLSpec, check_stl, stl

rtamt_installed = pytest.mark.skipif(
    not stl._PYTHON.is_file(), reason="isolated .tools/rtamt venv is not installed"
)

DT = 1e-3


def times(end: float) -> np.ndarray:
    return np.arange(round(end / DT) + 1) * DT


def trace(t, y=None, u=None) -> dict:
    zeros = np.zeros_like(t)
    return {"t": t, "u": zeros if u is None else u, "y": zeros if y is None else y}


T = times(10.0)
FIRST = trace(T, 1 - np.exp(-T))
SETTLE = {"y0": 0.0, "r": 1.0, "eps": 0.02, "t_hold": 1.0}


def prop(result, name: str) -> dict:
    return result.evidence["properties"][name]


@pytest.mark.parametrize(
    ("ts", "status", "rho"),
    [(3.8, Status.FAIL, 0.02 - np.exp(-3.8)), (4.0, Status.PASS, 0.02 - np.exp(-4.0))],
)
def test_first_order_settling(ts: float, status: Status, rho: float) -> None:
    result = check_stl(trace=FIRST, spec=STLSpec(**SETTLE, ts=ts), tol=0.0)
    assert result.check == STL_CHECK_ID
    assert result.status is status
    assert result.value == pytest.approx(rho, abs=1e-4)
    assert prop(result, "settling")["rho"] == pytest.approx(rho, abs=1e-4)
    assert prop(result, "settling")["t_at"] == pytest.approx(ts, abs=DT)
    assert result.evidence["samples"] == len(T)
    assert result.tolerance == {"abs": 0.0}


def test_first_order_overshoot() -> None:
    result = check_stl(trace=FIRST, spec={"y0": 0, "r": 1, "os_max": 0.05}, tol=0.0)
    assert result.status is Status.PASS
    assert list(result.evidence["properties"]) == ["overshoot"]  # None properties ignored


@pytest.mark.parametrize(
    ("os_max", "status", "rho"), [(0.15, Status.FAIL, -0.0130), (0.20, Status.PASS, 0.0370)]
)
def test_second_order_overshoot(os_max: float, status: Status, rho: float) -> None:
    zeta = 0.5
    wd = np.sqrt(1 - zeta**2)
    y = 1 - np.exp(-zeta * T) * (np.cos(wd * T) + zeta / wd * np.sin(wd * T))
    result = check_stl(trace=trace(T, y), spec=STLSpec(y0=0, r=1, os_max=os_max), tol=0.0)
    assert result.status is status
    assert prop(result, "overshoot")["rho"] == pytest.approx(rho, abs=1e-4)
    assert prop(result, "overshoot")["t_at"] == pytest.approx(np.pi / wd, abs=DT)


@pytest.mark.parametrize(
    ("rate_max", "status", "rho", "rho_hat"),
    [(1.9, Status.FAIL, -0.1, -0.0526), (2.1, Status.PASS, 0.1, 0.0476)],
)
def test_actuator_rate(rate_max: float, status: Status, rho: float, rho_hat: float) -> None:
    t = times(1.0)
    spec = STLSpec(y0=0, r=1, rate_max=rate_max)
    result = check_stl(trace=trace(t, u=2 * t), spec=spec, tol=0.0)
    assert result.status is status
    assert prop(result, "actuator_rate")["rho"] == pytest.approx(rho, abs=1e-4)
    assert result.value == pytest.approx(rho_hat, abs=1e-4)


def test_saturation_on_the_limit_is_indeterminate() -> None:
    spec = STLSpec(y0=0, r=1, u_min=-1.0, u_max=1.0)
    short = {"t": [0.0, 1.0, 2.0], "u": [0.0, 1.0, 1.0], "y": [0.0, 1.0, 1.0]}
    result = check_stl(trace=short, spec=spec, tol=1e-6)
    assert result.status is Status.INDETERMINATE
    assert result.reason == "indeterminate: saturation"
    assert prop(result, "saturation") == {"rho": 0.0, "rho_hat": 0.0, "t_at": 1.0, "ok": None}


def test_short_trace() -> None:
    t = times(4.5)
    short = trace(t, 1 - np.exp(-t))
    result = check_stl(trace=short, spec=STLSpec(**SETTLE, ts=4.0), tol=0.0)
    assert result.status is Status.INDETERMINATE
    assert "trace_too_short" in result.reason
    assert result.value is None
    # A violation that was observed is still a violation.
    both = STLSpec(**SETTLE, ts=4.0, u_min=1.0, u_max=2.0)
    assert check_stl(trace=short, spec=both, tol=0.0).status is Status.FAIL


def test_negative_step_matches_positive() -> None:
    spec = STLSpec(**{**SETTLE, "r": -1.0}, ts=3.8)
    result = check_stl(trace=trace(T, -(1 - np.exp(-T))), spec=spec, tol=0.0)
    assert result.value == pytest.approx(0.02 - np.exp(-3.8), abs=1e-4)


@pytest.mark.parametrize(
    ("extra", "status"),
    [
        ({"os_max": 0.05, "ts": 3.8}, Status.FAIL),  # FAIL + PASS
        ({"os_max": 0.05, "u_min": 0.0, "u_max": 1.0}, Status.INDETERMINATE),  # u on u_min
    ],
)
def test_composition(extra: dict, status: Status) -> None:
    spec = {**SETTLE, "ts": 4.0, **extra}
    assert check_stl(trace=FIRST, spec=spec, tol=0.0).status is status


GOOD_TRACE = {"t": [0.0, 1.0], "u": [0.0, 0.0], "y": [0.0, 1.0]}
GOOD_SPEC = {"y0": 0.0, "r": 1.0, "os_max": 0.1}
SAT = {"u_min": -1.0, "u_max": 1.0}


@pytest.mark.parametrize(
    "change",
    [
        {"trace": {"t": [0.0], "u": [0.0], "y": [0.0]}},
        {"trace": {"t": [], "u": [], "y": []}},
        {"trace": {**GOOD_TRACE, "u": [0.0]}},
        {"trace": {**GOOD_TRACE, "y": [0.0, float("nan")]}},
        {"trace": {**GOOD_TRACE, "u": [0.0, float("inf")]}},
        {"trace": {**GOOD_TRACE, "y": [0.0, True]}},
        {"trace": {**GOOD_TRACE, "t": [0.0, 0.0]}},
        {"trace": {**GOOD_TRACE, "x": [0.0, 0.0]}},
        {"trace": []},
        {"spec": None},
        {"spec": {"r": 1.0, "os_max": 0.1}},
        {"spec": {**GOOD_SPEC, "extra": 1}},
        {"spec": {**GOOD_SPEC, "r": 0.0}},
        {"spec": {**GOOD_SPEC, "y0": float("nan")}},
        {"spec": {**GOOD_SPEC, "r": True}},
        {"spec": {**GOOD_SPEC, "os_max": -0.1}},
        {"spec": {**GOOD_SPEC, **SAT, "u_min": 1.0}},
        {"spec": {**GOOD_SPEC, "u_min": -1.0}},
        {"spec": {**GOOD_SPEC, "u_max": 1.0}},
        {"spec": {**GOOD_SPEC, "rate_max": 0.0}},
        {"spec": {**GOOD_SPEC, "ts": 0.0}},
        {"spec": {**GOOD_SPEC, "ts": 0.0, "eps": 0.1}},
        {"spec": {**GOOD_SPEC, "ts": 0.0, "eps": 0.0, "t_hold": 1.0}},
        {"spec": {**GOOD_SPEC, "ts": 0.0, "eps": 0.1, "t_hold": 0.0}},
        {"spec": {"y0": 0.0, "r": 1.0}},
        {"spec": STLSpec(y0=0.0, r=1.0)},
        {"tol": -1.0},
        {"tol": float("nan")},
        {"tol": True},
        {"tol": None},
    ],
)
def test_bad_input(change: dict) -> None:
    kwargs = {"trace": GOOD_TRACE, "spec": GOOD_SPEC, "tol": 0.0, **change}
    with pytest.raises(ValueError):
        stl._check(**kwargs)
    result = check_stl(**kwargs)
    assert result.status is Status.INDETERMINATE
    assert result.evidence["error"] == "ValueError"


@pytest.mark.parametrize(
    "spec",
    [
        {"y0": -1e308, "r": 1e308, "os_max": 0.1},
        {"y0": 0.0, "r": 1.0, "u_min": -1e308, "u_max": 1e308},
    ],
)
def test_overflow_is_indeterminate(spec: dict) -> None:
    result = check_stl(trace=GOOD_TRACE, spec=spec, tol=0.0)
    assert result.status is Status.INDETERMINATE
    assert result.evidence["error"] == "FloatingPointError"


def test_timeout_kills_only_the_runner() -> None:
    with pytest.raises(stl.RtamtError, match="rtamt_timeout"):
        stl._run_rtamt(
            {},
            [sys.executable, "-c", "import time; time.sleep(30)"],
            0.2,
        )


def test_rtamt_is_not_imported() -> None:
    assert "rtamt" not in sys.modules


def test_result_carries_rtamt_provenance() -> None:
    result = check_stl(trace=FIRST, spec=STLSpec(**SETTLE, ts=4.0), tol=0.0)
    assert result.evidence["tool"] == "rtamt"
    assert result.evidence["tool_version"] == "0.4.10"
    assert len(result.evidence["input_sha256"]) == 64


def test_non_uniform_dt_is_indeterminate() -> None:
    bad = {"t": [0.0, 1.0, 3.0], "u": [0.0] * 3, "y": [0.0, 1.0, 1.0]}
    result = check_stl(trace=bad, spec=GOOD_SPEC, tol=0.0)
    assert result.status is Status.INDETERMINATE
    assert "uniformly spaced" in result.evidence["message"]


# --- fail-closed: the runner is replaced by a real helper script via ``command`` ---------

FAKE_OK = """
import hashlib, json, sys
req = json.load(sys.stdin)
{edit}
json.dump(resp, sys.stdout)
"""
ECHO = (
    "resp = {'tool': 'rtamt', 'tool_version': '0.4.10', 'python_version': '3', "
    "'semantics': 'discrete-time', 'input_sha256': req['input_sha256'], "
    "'results': [{'name': s['name'], 'rho': RHO} for s in req['specs']]}\n"
)


def fake(tmp_path, body: str) -> list[str]:
    path = tmp_path / "fake_runner.py"
    path.write_text(textwrap.dedent(body))
    return [sys.executable, str(path)]


def fake_response(tmp_path, rho: str = "0.5", extra: str = "") -> list[str]:
    return fake(tmp_path, FAKE_OK.format(edit=ECHO.replace("RHO", rho) + extra))


@pytest.mark.parametrize(
    ("body", "text"),
    [
        ("import sys; sys.exit(3)", "rtamt_failed"),
        ("print('not json')", "rtamt_malformed"),
        ("print('[]')", "rtamt_malformed"),
        ("import time; time.sleep(60)", "rtamt_timeout"),
    ],
)
def test_runner_failures_are_indeterminate(tmp_path, body: str, text: str) -> None:
    command = fake(tmp_path, body)
    limit = 1.0 if text == "rtamt_timeout" else 30.0  # interpreter start-up can take seconds
    with pytest.raises(stl.RtamtError, match=text):
        stl._check(GOOD_TRACE, GOOD_SPEC, 0.0, command=command, timeout=limit)
    result = stl.run_check(
        STL_CHECK_ID, stl._check, GOOD_TRACE, GOOD_SPEC, 0.0, command=command, timeout=limit
    )
    assert result.status is Status.INDETERMINATE
    assert result.evidence["error"] == "RtamtError"
    assert text in result.evidence["message"]


@pytest.mark.parametrize(
    ("extra", "text"),
    [
        ("resp['input_sha256'] = '0' * 64\n", "rtamt_hash_mismatch"),
        ("resp['tool_version'] = '0.4.9'\n", "rtamt_version"),
        ("resp['extra'] = 1\n", "rtamt_malformed"),
        ("resp['results'] = []\n", "rtamt_malformed"),
        ("resp['results'][0]['rho'] = None\n", "rtamt_malformed"),
        ("resp['results'][0]['rho'] = True\n", "rtamt_malformed"),
    ],
)
def test_bad_responses_are_indeterminate(tmp_path, extra: str, text: str) -> None:
    command = fake_response(tmp_path, extra=extra)
    with pytest.raises(stl.RtamtError, match=text):
        stl._check(GOOD_TRACE, GOOD_SPEC, 0.0, command=command)


def test_missing_runner_is_indeterminate(tmp_path) -> None:
    command = [str(tmp_path / "no-such-python")]
    with pytest.raises(stl.RtamtError, match="rtamt_unavailable"):
        stl._check(GOOD_TRACE, GOOD_SPEC, 0.0, command=command)


def test_missing_venv_or_runner_is_indeterminate(tmp_path) -> None:
    with pytest.raises(stl.RtamtError, match="rtamt_unavailable"):
        stl._default_command(python=tmp_path / "missing" / "python")
    with pytest.raises(stl.RtamtError, match="rtamt_unavailable"):
        stl._default_command(runner=tmp_path / "missing.py")


def test_runner_env_is_an_allowlist(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-SECRET")
    dump = tmp_path / "env.json"
    script = tmp_path / "dump_env.py"
    script.write_text(
        f"import json, os, sys\nopen({str(dump)!r}, 'w').write(json.dumps(sorted(os.environ)))\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    with pytest.raises(stl.RtamtError, match="rtamt_failed"):
        stl._check(GOOD_TRACE, GOOD_SPEC, 0.0, command=[sys.executable, str(script)])
    names = {name.upper() for name in json.loads(dump.read_text(encoding="utf-8"))}
    assert "PERPLEXITY_API_KEY" not in names
    assert "PATH" in names


@pytest.mark.skipif(sys.platform != "win32", reason="taskkill is the Windows kill path")
def test_kill_tree_runs_taskkill_by_absolute_path(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(stl.subprocess, "run", lambda argv, **_: calls.append(argv))

    class Proc:
        pid = 4242

        def kill(self) -> None:
            pass

    stl._kill_tree(Proc())
    assert os.path.isabs(calls[0][0])
    assert os.path.basename(calls[0][0]).lower() == "taskkill.exe"


def test_numpy_disagreement_is_indeterminate(tmp_path) -> None:
    # rtamt (here: the helper) says +0.5 where NumPy computes 0.1 - (1 - 1) = 0.1.
    result = stl._check(GOOD_TRACE, GOOD_SPEC, 0.0, command=fake_response(tmp_path, "0.5"))
    assert result.status is Status.INDETERMINATE
    assert result.reason == "oracle_disagreement: overshoot"


def test_numpy_agreement_through_helper(tmp_path) -> None:
    result = stl._check(GOOD_TRACE, GOOD_SPEC, 0.0, command=fake_response(tmp_path, "0.1"))
    assert result.status is Status.PASS


@rtamt_installed
def test_numpy_matches_rtamt_on_every_property() -> None:
    spec = STLSpec(**SETTLE, ts=4.0, os_max=0.05, u_min=-1.0, u_max=1.0, rate_max=2.0)
    result = check_stl(trace=trace(T, 1 - np.exp(-T), np.sin(T)), spec=spec, tol=0.0)
    s, (t, u, y) = stl._spec(spec), stl._trace(trace(T, 1 - np.exp(-T), np.sin(T)))
    for name, (rho_np, _, _) in stl._numpy_check(s, t, u, y).items():
        assert prop(result, name)["rho"] == pytest.approx(rho_np, abs=1e-9)
    assert result.reason is None or "oracle_disagreement" not in result.reason


def test_bound_fields_survive_oracle_request_conversion():
    spec = STLSpec(y0=0, r=1, ts=2, eps=0.05, t_hold=1.5, u_min=-2, u_max=3)
    request = stl._spec(spec)
    assert request["t_hold"] == spec.t_hold == 1.5
    assert request["u_min"] == spec.u_min == -2
    assert request["u_max"] == spec.u_max == 3
