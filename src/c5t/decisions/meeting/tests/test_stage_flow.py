"""The plan stage as a chat flow: meeting, requirements with reasons, plan, execution, back."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.decisions.meeting import machine_calls, stage_handoff, stage_run
from c5t.decisions.meeting.cli import main
from c5t.decisions.meeting.errors import DecisionsError
from c5t.decisions.meeting.plan_stage import EXECUTION, MEETING, PLAN, REQUIREMENTS, Stage

CRITERION = (
    'metric = "overshoot"\ncomparator = "<="\ntarget = 0.05\ncheck = "x.one"\ninput = "in.json"\n'
)


@pytest.fixture
def fake_runs(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Machine calls answer at once: a check says PASS, a search answers, flows say ok."""
    seen: list[list[str]] = []

    def run(argv, folder, tool=None):
        seen.append(argv)
        folder.mkdir(parents=True, exist_ok=True)
        tool = tool or machine_calls.allowed(argv)
        status = "PASS" if tool.machine == "verification" else ""
        if any(word.endswith("missing.json") for word in argv):
            status = ""
        return {
            "machine": tool.machine,
            "argv": argv,
            "exit": 0,
            "status": status,
            "stderr_tail": "",
        }

    monkeypatch.setattr(machine_calls, "run", run)
    return seen


def _stage(tmp_path: Path, gate_root: str = "") -> Stage:
    stage = Stage(tmp_path / "root", "P1")
    stage.open("What overshoot can the ratio loop take?", "owner", gate_root=gate_root)
    stage.ask("luna", ["c5t-check", "x.one", "--input", "in.json"])  # turn 1
    stage.ask("qwen", ["c5t-search", "find", "overshoot belt CVT"])  # turn 2
    return stage


def test_requirements_need_the_step_and_the_owner(tmp_path, fake_runs) -> None:
    stage = _stage(tmp_path)
    with pytest.raises(DecisionsError, match="go to requirements"):
        stage.draft("R-OS", "qwen", CRITERION)
    with pytest.raises(DecisionsError, match="only owner"):
        stage.goto(REQUIREMENTS, "qwen")
    with pytest.raises(DecisionsError, match="make-plan"):
        stage.goto(PLAN, "owner")
    assert stage.goto(REQUIREMENTS, "owner")["phase"] == REQUIREMENTS


def test_reasons_say_what_kind_they_are(tmp_path, fake_runs) -> None:
    stage = _stage(tmp_path)
    stage.goto(REQUIREMENTS, "owner")
    stage.draft("R-OS", "qwen", CRITERION)
    for args, why in [
        (("qwen", "judgment", "I think so"), "owner"),
        (("luna", "check", "", 2), "verification"),
        (("luna", "check", ""), "needs the stage turn"),
        (("luna", "source", ""), "needs the stage turn"),
        (("luna", "source", "", 99), "no turn 99"),
        (("luna", "guess", "x"), "one of"),
    ]:
        with pytest.raises(DecisionsError, match=why):
            stage.reason("R-OS", *args)
    row = stage.reason("R-OS", "luna", "check", "", 1)
    assert row["reasons"][0] | {"at": ""} == {
        "kind": "check",
        "by": "luna",
        "text": "",
        "turn": 1,
        "call": "calls/001/call.json",
        "status": "PASS",
        "at": "",
    }
    stage.reason("R-OS", "qwen", "source", "", 2)
    stage.reason("R-OS", "qwen", "source", "Ogata, 5th ed., sec. 5-3")
    row = stage.reason("R-OS", "owner", "judgment", "Belt slip needs the margin.")
    assert [r["kind"] for r in row["reasons"]] == ["check", "source", "source", "judgment"]


def _planned(tmp_path: Path) -> Stage:
    stage = _stage(tmp_path, str(tmp_path))
    stage.goto(REQUIREMENTS, "owner")
    stage.draft("R-OS", "qwen", CRITERION)
    stage.draft("R-NOTE", "qwen", 'metric = "settling"\n')
    stage.draft("R-WAIT", "qwen", 'metric = "rise"\n')
    with pytest.raises(DecisionsError, match="no reason yet"):
        stage.lock("R-OS", "owner")
    stage.reason("R-OS", "luna", "check", "", 1)
    stage.reason("R-NOTE", "owner", "judgment", "Settling matters less here.")
    with pytest.raises(DecisionsError, match="only owner"):
        stage.lock("R-OS", "qwen")
    stage.lock("R-OS", "owner")
    stage.lock("R-NOTE", "owner")
    with pytest.raises(DecisionsError, match="LOCKED"):
        stage.draft("R-OS", "qwen", CRITERION)
    with pytest.raises(DecisionsError, match="only owner"):
        stage.make_plan("qwen")
    with pytest.raises(DecisionsError, match="after make-plan"):
        stage.approve_plan("owner", "sha256:x")
    assert stage.make_plan("owner")["phase"] == PLAN
    draft = Path(stage_handoff.write_handoff(stage)["plan_draft"]).read_text("utf-8")
    locked, rest = draft.split("## Still DRAFT")
    assert "R-OS" in locked and "check (luna, turn 1, PASS)" in locked and "R-WAIT" in rest
    return stage


def test_flow_from_meeting_to_execution_and_back(tmp_path, fake_runs) -> None:
    stage = _planned(tmp_path)
    sha = stage_handoff.plan_sha256(stage)
    with pytest.raises(DecisionsError, match="approved plan"):
        stage_run.execute(stage, "owner", ["c5t-flows", "status", "--run", "r"])
    assert stage.approve_plan("owner", sha)["phase"] == EXECUTION
    ran = stage_run.execute(stage, "owner", ["c5t-flows", "status", "--run", "r"])
    assert ran["kind"] == "execute" and ran["exit"] == 0
    for bad in (["c5t-harness", "run"], ["c5t-flows", "rm"], []):
        with pytest.raises(DecisionsError, match="execution runs"):
            stage_run.execute(stage, "owner", bad)
    verdict = stage_run.judge(stage, "owner")
    assert verdict["met"] is False and verdict["not_judged"] == ["R-NOTE"]
    assert [(r["id"], r["status"]) for r in verdict["judged"]] == [
        ("GATE", "PASS"),
        ("R-OS", "PASS"),
    ]
    assert (
        verdict["judged"][-1]["fingerprint"].startswith("sha256:")
        or verdict["judged"][-1]["fingerprint"]
    )
    assert stage_run.out_of_date(stage) == []
    assert fake_runs[-1][-1] == str(stage.path.parent.parent / "in.json")
    (stage.path / "plan-draft.md").write_text("changed by hand", "utf-8")
    with pytest.raises(DecisionsError, match="not changed"):
        stage_run.execute(stage, "owner", ["c5t-flows", "status", "--run", "r"])
    with pytest.raises(DecisionsError, match="say why"):
        stage.unlock("R-OS", "owner", " ")
    stage.unlock("R-OS", "owner", "The owner wants 8 percent after the slip test.")
    assert stage_run.out_of_date(stage) == ["R-OS"]
    status = stage.status()
    assert status["phase"] == REQUIREMENTS and not status["plan_approved"]
    with pytest.raises(DecisionsError, match="not LOCKED"):
        stage.unlock("R-OS", "owner", "again")
    with pytest.raises(DecisionsError, match="judge runs in execution"):
        stage_run.judge(stage, "owner")
    assert stage.goto(MEETING, "owner")["phase"] == MEETING
    assert stage.requirements().rows()["R-OS"]["history"][0]["revision"] == 1


def test_judge_with_nothing_to_check_is_not_met(tmp_path, fake_runs) -> None:
    stage = _stage(tmp_path)
    stage.goto(REQUIREMENTS, "owner")
    stage.draft("R-A", "qwen", 'metric = "a"\n')
    missing = (tmp_path / "missing.json").as_posix()
    stage.draft("R-B", "qwen", f'check = "x.one"\ninput = "{missing}"\n')
    stage.reason("R-B", "owner", "judgment", "mine")
    stage.lock("R-B", "owner")
    stage.reason("R-A", "owner", "judgment", "mine")
    stage.lock("R-A", "owner")
    stage.make_plan("owner")
    stage_handoff.write_handoff(stage)
    stage.approve_plan("owner", stage_handoff.plan_sha256(stage))
    verdict = stage_run.judge(stage, "owner")
    assert verdict["met"] is False and verdict["not_judged"] == ["R-A"]
    assert {k: verdict["judged"][0][k] for k in ("id", "status", "why")} == {
        "id": "R-B",
        "status": "",
        "why": f"input {missing} not found",
    }


def test_model_check_first_and_real_data_through_the_same_check(tmp_path, fake_runs) -> None:
    stage = _stage(tmp_path)
    stage.goto(REQUIREMENTS, "owner")
    stage.draft(
        "R-USE",
        "qwen",
        'check = "x.one"\nneeds = ["R-MODEL"]\n[inputs]\nsim = "sim.json"\ncar = "car.json"\n',
    )
    stage.draft("R-MODEL", "qwen", 'check = "x.one"\ninput = "/abs/missing.json"\n')
    stage.draft("R-LOOP-A", "qwen", 'check = "x.one"\ninput = "a.json"\nneeds = ["R-LOOP-B"]\n')
    stage.draft("R-LOOP-B", "qwen", 'check = "x.one"\ninput = "b.json"\nneeds = ["R-LOOP-A"]\n')
    for req in ("R-USE", "R-MODEL", "R-LOOP-A", "R-LOOP-B"):
        stage.reason(req, "owner", "judgment", "mine")
        stage.lock(req, "owner")
    stage.make_plan("owner")
    stage_handoff.write_handoff(stage)
    stage.approve_plan("owner", stage_handoff.plan_sha256(stage))
    verdict = stage_run.judge(stage, "owner")
    rows = [(r["id"], r["source"], r["status"]) for r in verdict["judged"]]
    assert rows[0] == ("R-MODEL", "", "") and ("R-USE", "", "") in rows
    use = next(r for r in verdict["judged"] if r["id"] == "R-USE")
    assert use["why"] == "needs ['R-MODEL'] met first" and verdict["met"] is False
    stage.unlock("R-MODEL", "owner", "model input fixed")
    stage.draft("R-MODEL", "qwen", 'check = "x.one"\ninput = "model.json"\n')
    stage.lock("R-MODEL", "owner")
    stage.make_plan("owner")
    stage_handoff.write_handoff(stage)
    stage.approve_plan("owner", stage_handoff.plan_sha256(stage))
    assert stage_run.out_of_date(stage) == ["R-MODEL"]
    verdict = stage_run.judge(stage, "owner")
    sources = {(r["id"], r["source"]): r["status"] for r in verdict["judged"]}
    assert sources[("R-USE", "car")] == sources[("R-USE", "sim")] == "PASS"


@pytest.mark.parametrize("failure", ["FAIL", "INDETERMINATE", ""])
def test_the_judge_gates_the_repo_first(tmp_path, fake_runs, monkeypatch, failure) -> None:
    stage = Stage(tmp_path / "root", "PG")
    stage.open("q", "owner", gate_root=str(tmp_path))
    stage.goto(REQUIREMENTS, "owner")
    stage.draft("R-A", "qwen", 'check = "x.one"\ninput = "a.json"\n')
    stage.reason("R-A", "owner", "judgment", "mine")
    stage.lock("R-A", "owner")
    stage.make_plan("owner")
    stage_handoff.write_handoff(stage)
    stage.approve_plan("owner", stage_handoff.plan_sha256(stage))
    verdict = stage_run.judge(stage, "owner")
    assert verdict["gate"] == "PASS" and verdict["judged"][0]["id"] == "GATE"
    assert verdict["met"] is True
    passing = machine_calls.run

    def gate_fails(argv, folder, tool=None):
        assert argv[1] == "gate.repo"
        record = passing(argv, folder, tool)
        return record | {"status": failure}

    monkeypatch.setattr(machine_calls, "run", gate_fails)
    verdict = stage_run.judge(stage, "owner")
    assert verdict["gate"] == failure and verdict["met"] is False
    reopened = Stage(tmp_path / "root", "PG")
    assert reopened.turns()[-1]["not_judged"] == ["R-A"]
    assert reopened.turns()[-1]["met"] is False
    assert stage_run.out_of_date(reopened) == ["R-A"]


def test_requirement_refusals(tmp_path, fake_runs) -> None:
    stage = _stage(tmp_path)
    stage.goto(REQUIREMENTS, "owner")
    with pytest.raises(DecisionsError, match="no requirement R-X"):
        stage.lock("R-X", "owner")
    with pytest.raises(DecisionsError, match="say who"):
        stage.draft("R-X", " ", CRITERION)
    with pytest.raises(DecisionsError, match="only owner"):
        stage.unlock("R-X", "qwen", "why")


def test_a_real_check_through_c5t_check(tmp_path) -> None:
    pytest.importorskip("pint", reason="the eCVT pack is an extra")
    pytest.importorskip("c5t.verification.packs.ecvt", reason="the eCVT pack is not on the path")
    stage = Stage(tmp_path, "P2")
    stage.open("Do the seeds repeat?", "owner")
    data = tmp_path / "in.json"
    data.write_text("[]", "utf-8")
    row = stage.ask("luna", ["c5t-check", "ecvt.seeds", "--input", str(data)])
    assert row["machine"] == "verification" and row["exit"] == 2 and row["status"] == ""
    with pytest.raises(DecisionsError, match="waits for the plan"):
        stage.ask("luna", ["c5t-check", "--list"])


def _cli(capsys, root: str, *words: str) -> tuple[int, dict]:
    code = main(["--root", root, *words])
    out, err = capsys.readouterr()
    return code, json.loads(out if code != 2 else err)


def test_command_line_walks_the_flow(tmp_path, fake_runs, capsys) -> None:
    root = str(tmp_path / "dec")
    crit = tmp_path / "R-OS.toml"
    crit.write_text(CRITERION, "utf-8")
    steps = [
        "stage open P1 --question Limit? --by owner",
        "stage ask P1 --by luna -- c5t-check x.one --input in.json",
        "stage goto P1 requirements --by owner",
        f"stage req draft P1 R-OS --by qwen --criterion-file {crit}",
        "stage req why P1 R-OS --by luna --kind check --turn 1",
        "stage req lock P1 R-OS --by owner",
        "stage make-plan P1 --by owner",
        "stage approve-plan P1 --by owner",
        "stage execute P1 --by owner -- c5t-flows status --run r",
        "stage judge P1 --by owner",
        "stage req unlock P1 R-OS --by owner --text later",
        "stage status P1",
    ]
    for words in steps:
        code, out = _cli(capsys, root, *words.split())
        assert code == 0, (words, out)
    assert out["phase"] == REQUIREMENTS and out["requirements"][0]["status"] == "DRAFT"
    code, err = _cli(capsys, root, *["stage", "execute", "P1", "--by", "owner", "c5t-flows"])
    assert code == 2 and "needs '--'" in err["error"]
    code, err = _cli(capsys, root, *["stage", "approve-plan", "P1", "--by", "owner"])
    assert code == 2
    assert _cli(capsys, root, "verify")[1]["ok"] is True
    kinds = [json.loads(line)["kind"] for line in (Path(root) / "receipts.jsonl").open()]
    assert kinds[-6:] == [
        "stage_lock",
        "stage_make_plan",
        "stage_approve_plan",
        "stage_execute",
        "stage_judge",
        "stage_unlock",
    ]


def test_approve_needs_the_written_plan(tmp_path, fake_runs, capsys) -> None:
    from c5t.decisions.meeting import stage_cli

    stage = _stage(tmp_path)
    stage.goto(REQUIREMENTS, "owner")
    stage.draft("R-A", "qwen", 'metric = "a"\n')
    stage.reason("R-A", "owner", "judgment", "mine")
    stage.lock("R-A", "owner")
    stage.make_plan("owner")

    class Args:
        by = "owner"

    with pytest.raises(DecisionsError, match="no plan-draft"):
        stage_cli.STEPS["approve-plan"](stage, Args())
