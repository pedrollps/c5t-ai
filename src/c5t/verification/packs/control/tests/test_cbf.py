"""CBF checks against real Z3 (no mocks, no network)."""

from __future__ import annotations

import json

import pytest
import z3

from c5t.verification.packs.common import Status
from c5t.verification.packs.control import check_cbf
from c5t.verification.packs.control.cbf import CBF_CHECK_ID

F = [[[0.0, [1]]]]  # xdot = u  ->  f = 0
G = [[[1.0, [0]]]]
H = [[1.0, [0]], [-1.0, [2]]]  # 1 - x^2
BOX = [[-2.0, 2.0]]


def cbf(**kwargs: object):
    args = {
        "f": F,
        "g": G,
        "h": H,
        "u": [[-1.0, [1]]],
        "alpha": 1.0,
        "box": BOX,
        "timeout_ms": 10000,
    }
    return check_cbf(**{**args, **kwargs})  # type: ignore[arg-type]


def test_stabilising_input_passes() -> None:
    result = cbf()
    assert result.check == CBF_CHECK_ID == "control.cbf"
    assert result.status is Status.PASS
    assert result.evidence["solver_result"] == "unsat"
    assert result.evidence["z3_version"]


def test_destabilising_input_fails_with_counterexample() -> None:
    result = cbf(u=[[1.0, [1]]])
    assert result.status is Status.FAIL
    cex = result.evidence["counterexample"]
    assert cex["h"] >= 0 > cex["condition"]  # type: ignore[index]
    assert 0 < abs(cex["x"][0]) <= 1  # type: ignore[index]


class _UnknownSolver:
    def set(self, *_args: object, **_kwargs: object) -> None:
        pass

    def add(self, *_args: object) -> None:
        pass

    def check(self) -> object:
        return z3.unknown

    def reason_unknown(self) -> str:
        return "timeout"


def test_unknown_solver_is_indeterminate() -> None:
    result = cbf(solver_factory=_UnknownSolver)
    assert result.status is Status.INDETERMINATE
    assert result.evidence["solver_result"] == "unknown"
    assert result.evidence["reason_unknown"] == "timeout"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"alpha": True},
        {"alpha": float("nan")},
        {"alpha": 0},
        {"alpha": -1.0},
        {"timeout_ms": True},
        {"timeout_ms": 0},
        {"box": [[2.0, -2.0]]},
        {"box": [[float("nan"), 1.0]]},
        {"box": [[True, 2.0]]},
        {"box": []},
        {"u": [[float("nan"), [1]]]},
        {"u": [[True, [1]]]},
        {"u": []},
        {"u": [[1.0, [1, 1]]]},
        {"u": [[1.0, [-1]]]},
        {"u": [[1.0, [True]]]},
        {"u": "x"},
        {"h": None},
        {"f": []},
        {"g": [[[1.0, [0]]], [[1.0, [0]]]]},
    ],
)
def test_bad_input_is_indeterminate(kwargs: dict[str, object]) -> None:
    assert cbf(**kwargs).status is Status.INDETERMINATE


@pytest.mark.parametrize("missing", ["f", "g", "h", "u", "alpha", "box", "timeout_ms"])
def test_no_hidden_defaults(missing: str) -> None:
    args = {
        "f": F,
        "g": G,
        "h": H,
        "u": [[-1.0, [1]]],
        "alpha": 1.0,
        "box": BOX,
        "timeout_ms": 1000,
    }
    del args[missing]
    with pytest.raises(TypeError):
        check_cbf(**args)  # type: ignore[arg-type]


def test_deterministic_json() -> None:
    for u in ([[-1.0, [1]]], [[1.0, [1]]]):
        first = json.dumps(cbf(u=u).evidence, sort_keys=True, allow_nan=False)
        assert first == json.dumps(cbf(u=u).evidence, sort_keys=True, allow_nan=False)
