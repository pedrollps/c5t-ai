"""The runner goes in order, stops where told, waits for the owner, resumes only untouched runs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.flows import runner
from c5t.flows.flowfile import FlowError
from c5t.flows.state import StateError

from .conftest import py, say, write_flow


def test_runs_in_order_and_finishes(tmp_path: Path) -> None:
    flow = write_flow(
        tmp_path / "f",
        [
            {"id": "a", "machine": "verification", "run": say("PASS", "fine")},
            {"id": "b", "machine": "memory", "run": py("print('plain text')")},
            {
                "id": "c",
                "machine": "visuals",
                "run": [*py("import sys; print(open(sys.argv[1]).read())"), "{out.a}"],
            },
        ],
    )
    out = runner.start(str(flow), tmp_path / "run", tmp_path, {}, {})
    assert out["state"] == "finished" and [s["status"] for s in out["steps"]] == [
        "PASS",
        "OK",
        "PASS",
    ]
    assert (tmp_path / "run" / "steps" / "b.txt").read_text("utf-8").strip() == "plain text"


def test_stops_and_resume_reruns_the_stopped_step(tmp_path: Path) -> None:
    flag = tmp_path / "flag"
    ok = f"'PASS' if os.path.exists({str(flag)!r}) else 'FAIL'"
    flow = write_flow(
        tmp_path / "f",
        [
            {
                "id": "a",
                "machine": "verification",
                "run": py(f"import json,os; print(json.dumps({{'status': {ok}}}))"),
            },
            {"id": "b", "machine": "verification", "run": say("PASS")},
        ],
    )
    out = runner.start(str(flow), tmp_path / "run", tmp_path, {}, {})
    assert (out["state"], out["at"], out["not_run"]) == ("stopped", "a", ["b"])
    flag.write_text("x")
    assert runner.advance(tmp_path / "run")["state"] == "finished"


def test_waits_for_owner_and_uses_their_answer(tmp_path: Path) -> None:
    flow = write_flow(
        tmp_path / "f",
        [
            {
                "id": "pick",
                "kind": "human",
                "machine": "decision",
                "ask": "Which?",
                "choices": ["A", "B"],
            },
            {
                "id": "use",
                "machine": "decision",
                "run": [
                    *py("import sys; print(sys.argv[1:])"),
                    "{answer.pick}",
                    "{by.pick}",
                    "{note.pick}",
                ],
            },
        ],
    )
    run = tmp_path / "run"
    out = runner.start(str(flow), run, tmp_path, {}, {})
    assert out["state"] == "waiting" and out["question"]["choices"] == ["A", "B"]
    assert runner.advance(run)["state"] == "waiting"
    for bad in (("C", "Owner"), ("A", " ")):
        with pytest.raises(FlowError):
            runner.answer(run, "pick", *bad, "")
    with pytest.raises(FlowError):
        runner.answer(run, "use", "A", "Owner", "")
    out = runner.answer(run, "pick", "B", "Owner", "")
    assert out["state"] == "finished"
    assert "'B', 'Owner', 'no reason given'" in (run / "steps" / "use.txt").read_text("utf-8")
    assert runner.status(run)["state"] == "as saved"


def test_a_refused_answer_can_be_given_again(tmp_path: Path) -> None:
    check = (
        "import sys, json; ok = sys.argv[1] == 'B'; "
        "print(json.dumps({'status': 'PASS' if ok else 'ERROR'}))"
    )
    flow = write_flow(
        tmp_path / "f",
        [
            {"id": "pick", "kind": "human", "machine": "decision", "ask": "Which?"},
            {"id": "use", "machine": "decision", "run": [*py(check), "{answer.pick}"]},
            {"id": "after", "machine": "memory", "run": say("PASS")},
        ],
    )
    run = tmp_path / "run"
    runner.start(str(flow), run, tmp_path, {}, {})
    out = runner.answer(run, "pick", "A", "Owner", "")
    assert (out["state"], out["at"]) == ("stopped", "use")
    out = runner.answer(run, "pick", "B", "Owner", "second try")
    assert out["state"] == "finished"
    with pytest.raises(FlowError):
        runner.answer(run, "pick", "A", "Owner", "")


def test_refuses_a_changed_flow_or_output(tmp_path: Path) -> None:
    steps = [
        {"id": "a", "machine": "verification", "run": say("PASS")},
        {"id": "b", "machine": "verification", "run": say("FAIL")},
    ]
    flow = write_flow(tmp_path / "f", steps)
    run = tmp_path / "run"
    runner.start(str(flow), run, tmp_path, {}, {})
    (run / "steps" / "a.json").write_text(json.dumps({"status": "PASS", "edited": True}))
    with pytest.raises(StateError, match="changed after it ran"):
        runner.advance(run)
    write_flow(tmp_path / "f", [*steps, {"id": "c", "machine": "memory", "run": say("PASS")}])
    with pytest.raises(StateError, match="changed since"):
        runner.advance(run)
    with pytest.raises(StateError, match="already holds"):
        runner.start(str(flow), run, tmp_path, {}, {})


def test_errors_skips_params_and_copies(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    (src / "x.txt").write_text("1")
    flow = write_flow(
        tmp_path / "f",
        [
            {
                "id": "copy",
                "kind": "copy",
                "machine": "setup",
                "source": "{path.data}",
                "dest": "data",
            },
            {
                "id": "skip",
                "machine": "visuals",
                "run": say("PASS"),
                "needs_module": "no_such_module_c5t",
            },
            {
                "id": "arg",
                "machine": "memory",
                "run": [*py("import sys; print(sys.argv[1])"), "{param.who}"],
            },
            {"id": "bad", "machine": "verification", "run": py("import sys; sys.exit('broken')")},
        ],
        params={"who": "default"},
        paths={"data": "data"},
    )
    run = tmp_path / "run"
    out = runner.start(str(flow), run, tmp_path, {"who": "Owner"}, {})
    assert [s["status"] for s in out["steps"]] == ["OK", "SKIPPED", "OK", "ERROR"]
    assert (run / "data" / "x.txt").read_text("utf-8") == "1"
    assert (run / "steps" / "arg.txt").read_text("utf-8").strip() == "Owner"
    assert "broken" in out["steps"][3]["reason"]
    with pytest.raises(FlowError, match="no parameter"):
        runner.start(str(flow), tmp_path / "run2", tmp_path, {"nope": "1"}, {})


def test_copy_outside_missing_source_timeout_and_unfilled(tmp_path: Path) -> None:
    cases = {
        "out": {"kind": "copy", "source": str(tmp_path), "dest": "../escape"},
        "none": {"kind": "copy", "source": str(tmp_path / "missing"), "dest": "x"},
        "slow": {"run": py("import time; time.sleep(5)"), "timeout_s": 0.5},
        "hole": {"run": [*py("pass"), "{answer.never}"]},
        "nofile": {"run": ["/no/such/program"]},
    }
    for name, step in cases.items():
        flow = write_flow(tmp_path / name, [{"id": "s", "machine": "setup", **step}])
        out = runner.start(str(flow), tmp_path / f"run-{name}", tmp_path, {}, {})
        assert out["steps"][0]["status"] == "ERROR", name
