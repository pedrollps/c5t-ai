"""Interlock satisfiability: UNSAT passes, SAT fails with a model, bad input is INDETERMINATE."""

from __future__ import annotations

import inspect
import json
import os
import sys

import pytest
import z3

from c5t.core.process import run_tool
from c5t.verification.packs.common import Status
from c5t.verification.packs.control import INTERLOCK_CHECK_ID, check_interlock, interlock

# A door interlock: the door may only open at standstill, and above 5 m/s the
# brake must be armed. Unsafe: door open while moving faster than 0.5 m/s.
VARIABLES = {"speed": "real", "door_open": "bool", "brake": "bool"}
GUARDS = [
    ["implies", "door_open", ["<=", "speed", 0.0]],
    ["implies", [">", "speed", 5], "brake"],
]
UNSAFE = ["and", "door_open", [">", "speed", 0.5]]


def run(**overrides: object):
    kwargs = {"variables": VARIABLES, "guards": GUARDS, "unsafe": UNSAFE, "timeout_ms": 5000}
    kwargs.update(overrides)
    return check_interlock(**kwargs)


def test_public_check_does_not_expose_a_solver_seam() -> None:
    assert "_solver_factory" not in inspect.signature(check_interlock).parameters


def test_safe_interlock_passes() -> None:
    result = run()
    assert result.status is Status.PASS
    assert result.check == INTERLOCK_CHECK_ID
    assert result.evidence["solver_result"] == "unsat"


def test_evidence_shape() -> None:
    evidence = run().evidence
    assert evidence["variables"] == {"brake": "bool", "door_open": "bool", "speed": "real"}
    assert evidence["guards"] == GUARDS
    assert evidence["unsafe"] == UNSAFE
    assert evidence["timeout_ms"] == 5000
    assert evidence["random_seed"] == 0
    assert evidence["semantics"] == "real_arithmetic"
    assert evidence["z3_version"] == z3.get_version_string()
    assert evidence["guards_sat"] == evidence["unsafe_sat"] == "sat"
    assert evidence["query"] == "guards AND unsafe"
    assert "(declare-fun speed () Real)" in evidence["smt2"]
    json.loads(run().to_json())


def test_loose_guard_fails_with_a_counterexample() -> None:
    guards = [["implies", "door_open", ["<=", "speed", 1.0]]]
    result = run(guards=guards)
    assert result.status is Status.FAIL
    model = result.value
    assert model["door_open"] is True
    speed = model["speed"]
    numerator, _, denominator = speed.partition("/")
    value = int(numerator) / int(denominator or 1)
    assert 0.5 < value <= 1.0
    assert result.evidence["counterexample"] == model


def test_no_guards_is_a_counterexample() -> None:
    assert run(guards=[]).status is Status.FAIL


def test_integer_and_linear_arithmetic() -> None:
    # clamp: 0 <= 2*u - 1 <= 9 with int u; unsafe: u > 5.
    variables = {"u": "int"}
    guards = [["<=", 0, ["-", ["*", 2, "u"], 1]], ["<=", ["+", ["*", "u", 2], -1], 9]]
    assert run(variables=variables, guards=guards, unsafe=[">", "u", 5]).status is Status.PASS
    result = run(variables=variables, guards=guards, unsafe=[">=", "u", 5])
    assert result.status is Status.FAIL
    assert result.value == {"u": 5}


def test_boolean_operators() -> None:
    variables = {"a": "bool", "b": "bool"}
    guards = [["or", "a", "b"], ["==", "a", ["not", "b"]], ["!=", "a", False]]
    result = run(variables=variables, guards=guards, unsafe=["==", "b", True])
    assert result.status is Status.PASS
    assert run(variables=variables, guards=guards, unsafe=["<", ["-", 1], 0]).status is Status.FAIL


def test_contradictory_guards_are_vacuous_not_pass() -> None:
    result = run(
        variables={"x": "real"}, guards=[[">", "x", 1], ["<", "x", 0]], unsafe=[">", "x", 5]
    )
    assert result.status is Status.INDETERMINATE
    assert result.reason == "vacuous_guards"
    assert result.evidence["guards_sat"] == "unsat"


def test_unsatisfiable_unsafe_is_vacuous_not_pass() -> None:
    result = run(variables={"x": "real"}, guards=[], unsafe=["and", [">", "x", 1], ["<", "x", 0]])
    assert result.status is Status.INDETERMINATE
    assert result.reason == "vacuous_unsafe"


class _UnknownAt:
    """Solver factory: real Z3 solvers, except the ``n``-th one answers unknown."""

    def __init__(self, n: int) -> None:
        self.n, self.calls = n, 0

    def __call__(self) -> z3.Solver:
        self.calls += 1
        if self.calls != self.n:
            return z3.Solver()

        class Unknown(z3.Solver):
            def check(self, *assumptions: object) -> z3.CheckSatResult:
                return z3.unknown

        return Unknown()


@pytest.mark.parametrize("n", [1, 2, 3])
def test_solver_unknown_is_indeterminate(n: int) -> None:
    result = interlock._check(VARIABLES, GUARDS, UNSAFE, 5000, _UnknownAt(n))
    assert result.status is Status.INDETERMINATE
    assert result.reason.startswith("solver returned unknown")
    assert "reason_unknown" in result.evidence


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"timeout_ms": 0}, "invalid timeout_ms"),
        ({"timeout_ms": True}, "invalid timeout_ms"),
        ({"timeout_ms": 1.5}, "invalid timeout_ms"),
        ({"variables": {}}, "non-empty dict"),
        ({"variables": [("speed", "real")]}, "non-empty dict"),
        ({"variables": {"speed": "float"}}, "sort in SORTS"),
        ({"variables": {"__import__('os')": "bool"}}, "identifier name"),
        ({"guards": "door_open"}, "guards must be a list"),
        ({"unsafe": "mystery"}, "undeclared variable"),
        ({"unsafe": ["eval", "speed"]}, "unknown operator"),
        ({"unsafe": ["*", "speed", "speed"]}, "linear only"),
        ({"unsafe": ["and", "speed"]}, "needs bool arguments"),
        ({"unsafe": ["not", "door_open", "brake"]}, "wrong number of arguments"),
        ({"unsafe": ["<", "speed"]}, "takes two arguments"),
        ({"unsafe": ["<", "door_open", "brake"]}, "cannot compare"),
        ({"unsafe": ["<", "door_open", 1]}, "cannot compare"),
        ({"unsafe": ["+", "speed", 1]}, "must be a Boolean expression"),
        ({"unsafe": [">", "speed", float("nan")]}, "non-finite number"),
        ({"unsafe": {"op": "and"}}, "expected a name"),
        ({"unsafe": []}, "expected a name"),
        ({"guards": [["-", "speed", 1, 2]]}, "wrong number of arguments"),
    ],
)
def test_malformed_declaration_is_indeterminate(overrides: dict, fragment: str) -> None:
    result = run(**overrides)
    assert result.status is Status.INDETERMINATE
    assert fragment in result.reason
    json.loads(result.to_json())


def test_inputs_are_keyword_only_and_required() -> None:
    with pytest.raises(TypeError):
        check_interlock(VARIABLES, GUARDS, UNSAFE, 5000)  # type: ignore[misc]
    with pytest.raises(TypeError):
        check_interlock(variables=VARIABLES)  # type: ignore[call-arg]


def test_deterministic_across_processes() -> None:
    code = (
        "import json, sys\n"
        "from c5t.verification.packs.control import check_interlock\n"
        "print(check_interlock(**json.loads(sys.argv[1])).to_json())\n"
    )
    kwargs = {
        "variables": {"speed": "real", "door_open": "bool", "brake": "bool"},
        "guards": [["implies", "door_open", ["<=", "speed", 1.0]]],
        "unsafe": UNSAFE,
        "timeout_ms": 5000,
    }
    outputs = set()
    for seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": os.pathsep.join(sys.path)}
        done = run_tool(
            [sys.executable, "-c", code, json.dumps(kwargs)],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        outputs.add(done.stdout)
    assert len(outputs) == 1
    assert json.loads(outputs.pop())["status"] == "FAIL"
