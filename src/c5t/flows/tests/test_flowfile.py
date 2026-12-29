"""Flow files are checked before a run; the shipped flows load; placeholders fill or refuse."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.flows.fill import FillError, fill
from c5t.flows.flowfile import FlowError, load, names

from .conftest import write_flow


def test_shipped_flows_load() -> None:
    assert names() == ["code-fix", "ecvt-reengage", "physics-to-decision", "technical-writing"]
    for n in names():
        flow = load(n)
        assert flow.steps and all(s.about for s in flow.steps)
    with pytest.raises(FlowError, match="no step"):
        load("code-fix").step("nope")


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [
            {"id": "a", "machine": "verification", "run": ["x"]},
            {"id": "a", "machine": "memory", "run": ["x"]},
        ],
        [{"id": "a", "machine": "sixth", "run": ["x"]}],
        [{"id": "a", "kind": "dance", "machine": "memory", "run": ["x"]}],
        [{"id": "a", "machine": "memory"}],
        [{"id": "a", "kind": "human", "machine": "decision"}],
    ],
)
def test_bad_flows(tmp_path: Path, steps: list) -> None:
    with pytest.raises(FlowError):
        load(str(write_flow(tmp_path / "f", steps)))


def test_unknown_flow() -> None:
    with pytest.raises(FlowError, match="known"):
        load("no-such-flow")


def test_fill(tmp_path: Path) -> None:
    ctx = {
        "root": str(tmp_path),
        "run": "R",
        "flow": "F",
        "params": {"n": "1"},
        "paths": {"d": "data"},
        "outs": {"a": "A.json"},
        "answers": {},
        "by": {},
        "notes": {},
    }
    assert fill("{run}/{flow}/{param.n}/{out.a}", ctx) == "R/F/1/A.json"
    assert fill("{path.d}", ctx) == str(tmp_path / "data")
    assert fill("{python}", ctx)
    assert fill("no holes {here", ctx) == "no holes {here"
    with pytest.raises(FillError):
        fill("{answer.pick}", ctx)
