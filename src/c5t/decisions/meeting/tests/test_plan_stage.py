"""The plan stage meeting loops through machines read-only; notes stay unconfirmed."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.core import caps
from c5t.decisions.meeting import machine_calls, stage_handoff
from c5t.decisions.meeting.cli import main
from c5t.decisions.meeting.errors import DecisionsError
from c5t.decisions.meeting.plan_stage import MEETING, Stage

from .conftest import SEATS

FACT = "Maximum percent overshoot of the ratio step response is 8 percent."


@pytest.fixture
def memory(tmp_path: Path) -> str:
    """A memory store with one verified fact, filled through memory's own command."""
    cfg = tmp_path / "memory.toml"
    cfg.write_text('[memory]\ndb = "db/memory.db"\nreceipts = "db/receipts.jsonl"\n', "utf-8")
    items = tmp_path / "items.json"
    row = {
        "id": "ADR-0102",
        "kind": "decision",
        "text": FACT,
        "scope": "ratio",
        "status": "verified",
        "source": "decision",
    }
    items.write_text(json.dumps({"items": [row]}), "utf-8")
    _memory(str(cfg), "add", "--items", str(items))
    return str(cfg)


def _memory(cfg: str, *args: str) -> dict:
    done = subprocess.run(  # noqa: S603 (test: fixed module, argv)
        [sys.executable, "-m", stage_handoff.MEMORY_MODULE, "--config", cfg, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(done.stdout)


def test_the_meeting_loops_through_machines_as_long_as_owner_wants(
    tmp_path: Path, memory: str
) -> None:
    stage = Stage(tmp_path / "root", "P1")
    stage.open("Which overshoot limit for the ratio loop?", "owner", "ratio", memory)
    stage.say("qwen", "Start from what memory already holds.")
    first = stage.ask("qwen", ["c5t-memory", "--config", memory, "lookup", "overshoot limit"])
    assert first["machine"] == "memory" and first["exit"] == 0
    stage.note("owner", "Maybe 8 percent is too tight for a belt CVT.")
    again = stage.ask("luna", ["c5t-memory", "--config", memory, "context", "--scope", "ratio"])
    assert again["n"] == 4 and again["exit"] == 0
    call = json.loads((stage.path / again["call"]).read_text("utf-8"))
    assert call["argv"][0] == "c5t-memory" and call["stderr_tail"] == ""
    assert stage.state()["phase"] == MEETING
    with pytest.raises(DecisionsError, match="lock at least one"):
        stage.make_plan("owner")
    assert stage.say("qwen", "one more thing")["n"] == 5


def test_a_verification_check_runs_and_its_verdict_is_kept(tmp_path: Path) -> None:
    pytest.importorskip("numpy", reason="the optimization pack is an extra")
    stage = Stage(tmp_path, "P2")
    stage.open("Is zeta 0.59 enough?", "owner")
    data = tmp_path / "in.json"
    data.write_text(json.dumps({"problem": "nope", "optional": True}), "utf-8")
    row = stage.ask("luna", ["c5t-optimization-check", "optimization.cma", "--input", str(data)])
    assert row["machine"] == "verification" and row["status"] == "FAIL"
    assert (stage.path / "calls" / "001").is_dir()


@pytest.mark.parametrize(
    "argv",
    [
        ["c5t-memory", "--config", "m.toml", "add", "--items", "x.json"],
        ["c5t-harness", "run"],
        ["c5t-decisions", "decide"],
        ["c5t-search", "zotero"],
        ["c5t-control-check", "--input", "x.json"],
        ["c5t-control-check", "data.hash", "--input", "x.json"],
        [],
    ],
)
def test_anything_that_may_write_waits_for_the_plan(tmp_path: Path, argv: list[str]) -> None:
    stage = Stage(tmp_path, "P3")
    stage.open("q", "owner")
    with pytest.raises(DecisionsError):
        stage.ask("qwen", argv)
    assert stage.state()["turns"] == 0


def test_subcommand_skips_options_and_their_values() -> None:
    tool = machine_calls.TOOLS["c5t-memory"]
    assert machine_calls.subcommand(tool, ["--config", "lookup", "context", "x"]) == "context"
    assert machine_calls.subcommand(tool, ["--k", "lookup"]) == "lookup"
    assert machine_calls.subcommand(tool, ["--config", "m.toml"]) == ""


def test_cap_stop_and_plain_text_are_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = caps.Capped(-9, "", "", "time cap: stopped after 300 s on the clock")
    monkeypatch.setattr(machine_calls.caps, "run", lambda *_a, **_k: stopped)
    out = machine_calls.run(["c5t-book", "where"], tmp_path / "c")
    assert out["status"] == "INDETERMINATE" and "time cap" in out["stderr_tail"]
    tool = machine_calls.TOOLS["c5t-book"]
    text = machine_calls._record(["c5t-book", "where"], tool, 0, b"not json", b"")
    assert text["json"] is None and text["text"] == "not json" and text["status"] == ""


def test_each_call_gets_its_solver_caps() -> None:
    assert machine_calls.kind(["c5t-check", "model.energy"]) == "omc"
    assert machine_calls.kind(["c5t-check", "field.ccx_beam"]) == "ccx"
    assert machine_calls.kind(["c5t-check", "lean.claims"]) == "lean"
    assert machine_calls.kind(["c5t-search", "find"]) == "check"


def test_a_real_runaway_check_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A planted check that never ends: the cap stops it and the judge gets no verdict."""
    monkeypatch.setitem(caps.DEFAULTS, "check", caps.Caps(wall_s=1.0))
    command = ["c5t-book", "where"]
    monkeypatch.setattr(
        machine_calls.caps, "run", _real_with(["-c", "import time; time.sleep(60)"])
    )
    out = machine_calls.run(command, tmp_path / "r")
    assert out["status"] == "INDETERMINATE" and out["cap"].startswith("time cap")


def _real_with(args: list[str]):
    real = caps.run

    def run(kind, _command, **kw):
        return real(kind, [sys.executable, *args], **kw)

    return run


def test_notes_go_to_memory_unconfirmed_once(tmp_path: Path, memory: str) -> None:
    stage = Stage(tmp_path / "root", "P4")
    stage.open("Belt or chain?", "owner", "ratio", memory)
    stage.note("owner", "A chain CVT could carry more torque at the same width.")
    assert stage_handoff.save_new_notes(stage)["sent"] == 1
    assert stage_handoff.save_new_notes(stage)["sent"] == 0
    found = _memory(memory, "lookup", "chain torque width")
    assert json.dumps(found).count("PS-P4-001") >= 1 and "unverified" in json.dumps(found)
    handoff = stage_handoff.write_handoff(stage)
    items = json.loads(Path(handoff["notes"]).read_text("utf-8"))["items"]
    assert items[0]["status"] == "unverified" and items[0]["source"] == "plan_stage"
    draft = Path(handoff["plan_draft"]).read_text("utf-8")
    assert "chain CVT" in draft and "nothing asked" in draft and "the owner approves" in draft


def test_no_memory_config_sends_nothing(tmp_path: Path) -> None:
    stage = Stage(tmp_path, "P5")
    stage.open("q", "owner")
    stage.note("qwen", "idea")
    assert stage_handoff.save_new_notes(stage) == {"sent": 0, "memory_config": ""}


def test_memory_refusing_the_notes_is_an_error(tmp_path: Path) -> None:
    stage = Stage(tmp_path, "P6")
    stage.open("q", "owner", memory_config=str(tmp_path / "missing.toml"))
    stage.note("qwen", "idea")
    with pytest.raises(DecisionsError, match="memory did not take"):
        stage_handoff.save_new_notes(stage)


def test_a_new_stage_starts_from_the_old_notes(tmp_path: Path) -> None:
    old = Stage(tmp_path, "P7")
    old.open("q", "owner")
    old.note("owner", "keep the belt")
    new = Stage(tmp_path, "P8")
    status = new.open("q2", "owner", from_stage=old)
    assert status["notes"][0]["text"] == "keep the belt"
    assert new.turns()[0]["carried_from"] == "P7"


@pytest.mark.parametrize("bad", ["", "a b", "a/b"])
def test_bad_ids_and_empty_turns(tmp_path: Path, bad: str) -> None:
    with pytest.raises(DecisionsError):
        Stage(tmp_path, bad)
    stage = Stage(tmp_path, "P9")
    with pytest.raises(DecisionsError, match="not found"):
        stage.state()
    assert stage.turns() == []
    with pytest.raises(DecisionsError):
        stage.open(" ", "owner")
    stage.open("q", "owner")
    with pytest.raises(DecisionsError, match="already exists"):
        stage.open("q", "owner")
    with pytest.raises(DecisionsError):
        stage.say(" ", "x")
    with pytest.raises(DecisionsError):
        stage.make_plan(" ")


def test_load_notes_takes_only_unverified_stage_notes(tmp_path: Path) -> None:
    path = tmp_path / "notes.json"
    path.write_text(
        json.dumps({"items": [{"id": "X", "text": "t", "source": "judge", "status": "verified"}]}),
        "utf-8",
    )
    with pytest.raises(DecisionsError, match="unverified"):
        stage_handoff.load_notes(path)
    path.write_text("[]", "utf-8")
    with pytest.raises(DecisionsError, match="not a plan stage"):
        stage_handoff.load_notes(path)


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict]:
    code = main([*args])
    out, err = capsys.readouterr()
    return code, json.loads(out if code != 2 else err)


def cli(capsys: pytest.CaptureFixture[str], root: str, words: str, *more: str) -> tuple[int, dict]:
    return run(capsys, "--root", root, *words.split(), *more)


def test_command_line_stage_end_to_end(
    tmp_path: Path, memory: str, capsys: pytest.CaptureFixture[str]
) -> None:
    root = str(tmp_path / "dec")
    lookup = ["c5t-memory", "--config", memory, "lookup", "overshoot"]
    opened = cli(capsys, root, "stage open P1 --question Limit? --by owner --memory-config", memory)
    assert opened[0] == 0 and opened[1]["memory_first"]["machine"] == "memory"
    code, row = cli(capsys, root, "stage note P1 --by owner --text", "Ask about 10 percent.")
    assert code == 0 and row["memory"]["sent"] == 1
    cli(capsys, root, "stage say P1 --by qwen --text ok")
    code, row = cli(capsys, root, "stage ask P1 --by qwen --", *lookup)
    assert code == 0 and row["machine"] == "memory"
    code, err = cli(capsys, root, "stage ask P1 --by qwen --", *lookup[:3], "add", "--items", "x")
    assert code == 2 and "waits for the plan" in err["error"]
    assert cli(capsys, root, "stage status P1")[1]["turns"] == 4
    code, err = cli(capsys, root, "stage ask P1 --by qwen c5t-book")
    assert code == 2 and "needs '--'" in err["error"]
    code, err = cli(capsys, root, "stage ask P1 -- c5t-book where")
    assert code == 2 and "--by" in err["error"]
    code, err = cli(capsys, root, "stage make-plan P1 --by owner")
    assert code == 2 and "lock at least one" in err["error"]
    assert cli(capsys, root, "verify")[1]["ok"] is True


def test_a_meeting_starts_from_the_stage_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "dec"
    stage = Stage(root, "P1")
    stage.open("Limit?", "owner")
    stage.note("owner", "Ask about 10 percent.")
    out = stage_handoff.write_handoff(stage)
    root = str(root)
    seats = tmp_path / "seats.json"
    seats.write_text(json.dumps([s.to_dict() for s in SEATS]), "utf-8")
    code, status = cli(
        capsys, root, "open --id M1 --question Limit? --seats", str(seats), "--notes", out["notes"]
    )
    assert code == 0 and status["plan_stage_notes"][0]["text"] == "Ask about 10 percent."
    reloaded = cli(capsys, root, "status M1")[1]
    assert reloaded["plan_stage_notes"] == status["plan_stage_notes"]


def test_relative_paths_are_made_absolute_from_where_they_were_typed(tmp_path: Path) -> None:
    argv = [
        "c5t-flows",
        "start",
        "f",
        "--run",
        "r1",
        "--root",
        str(tmp_path / "abs"),
        "--path",
        "ecvt=d/x",
        "-",
    ]
    got = machine_calls.absolute(argv, tmp_path)
    assert got[4] == str(tmp_path / "r1") and got[6] == str(tmp_path / "abs")
    assert got[8] == f"ecvt={tmp_path / 'd' / 'x'}" and got[-1] == "-"
    assert machine_calls.absolute(["c5t-check", "a.b", "--input", "-"], tmp_path)[-1] == "-"
