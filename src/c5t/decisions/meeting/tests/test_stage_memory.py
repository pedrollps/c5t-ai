"""Memory in the plan stage loop: read first, locks and judge rows kept, tries braked at three."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.decisions.meeting import machine_calls, stage_handoff, stage_memory
from c5t.decisions.meeting.cli import main
from c5t.decisions.meeting.errors import DecisionsError
from c5t.decisions.meeting.plan_stage import Stage


@pytest.fixture
def verdicts(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Checks answer from this table (the test changes it); other machines answer empty."""
    table = {"x.one": "FAIL"}

    def run(argv, folder, tool=None):
        folder.mkdir(parents=True, exist_ok=True)
        tool = tool or machine_calls.allowed(argv)
        status = table.get(argv[1], "") if tool.machine == "verification" else ""
        return {
            "machine": tool.machine,
            "argv": argv,
            "exit": 0,
            "status": status,
            "stderr_tail": "",
            "json": None,
        }

    monkeypatch.setattr(machine_calls, "run", run)
    return table


EXECUTE = ["execute", "P1", "--by", "owner", "--", "c5t-flows", "status", "--run", "r"]


def _memory(tmp_path: Path) -> str:
    cfg = tmp_path / "memory.toml"
    cfg.write_text('[memory]\ndb = "db/m.db"\nreceipts = "db/r.jsonl"\n', "utf-8")
    return str(cfg)


def _history(cfg: str, intent: str) -> list[dict]:
    done = subprocess.run(  # noqa: S603 (test: fixed module, argv)
        [
            sys.executable,
            "-m",
            stage_memory.SESSION,
            "--config",
            cfg,
            "history",
            "--intent",
            intent,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(done.stdout)["tries"]


def _cli(capsys, root: str, *words: str) -> tuple[int, dict]:
    code = main(["--root", root, "stage", *words])
    out, err = capsys.readouterr()
    return code, json.loads(out if code != 2 else err)


def _approved(capsys, root: str, crit: Path) -> None:
    for words in (
        "make-plan P1 --by owner",
        "approve-plan P1 --by owner",
    ):
        assert _cli(capsys, root, *words.split())[0] == 0
    del crit


def _open_with_memory(capsys, root, cfg) -> None:
    code, opened = _cli(
        capsys,
        root,
        "open",
        "P1",
        "--question",
        "Re-engage?",
        "--by",
        "owner",
        "--memory-config",
        cfg,
    )
    assert code == 0 and opened["memory_first"]["argv"][3] == "attend"


def test_memory_reads_first_keeps_everything_and_brakes(tmp_path, verdicts, capsys) -> None:
    cfg, root = _memory(tmp_path), str(tmp_path / "dec")
    crit = tmp_path / "R.toml"
    crit.write_text('check = "x.one"\ninput = "in.json"\n', "utf-8")
    _open_with_memory(capsys, root, cfg)
    for words in (
        "goto P1 requirements --by owner",
        f"req draft P1 R --by qwen --criterion-file {crit}",
        "req why P1 R --by owner --kind judgment --text mine",
    ):
        assert _cli(capsys, root, *words.split())[0] == 0
    code, row = _cli(capsys, root, *["req", "lock", "P1", "R", "--by", "owner"])
    assert code == 0 and row["memory"] == 1
    _approved(capsys, root, crit)
    for n in range(3):
        code, out = _cli(capsys, root, *EXECUTE)
        assert code == 0, out
        code, verdict = _cli(capsys, root, *["judge", "P1", "--by", "owner"])
        assert verdict["met"] is False and verdict["memory"]["try"] == "fail"
        code, err = _cli(capsys, root, *EXECUTE)
        assert code == 2 and "memory blocks" in err["error"]
        if n < 2:  # a new plan is a new try: change the requirement and plan again
            _cli(capsys, root, *f"req unlock P1 R --by owner --text try{n}".split())
            crit.write_text(f'check = "x.one"\ninput = "in{n}.json"\n', "utf-8")
            _cli(capsys, root, *f"req draft P1 R --by qwen --criterion-file {crit}".split())
            _cli(capsys, root, *["req", "lock", "P1", "R", "--by", "owner"])
            _approved(capsys, root, crit)
    tries = _history(cfg, "stage:P1")
    assert [t["outcome"] for t in tries] == ["fail", "fail", "fail"]
    found = subprocess.run(  # noqa: S603 (test)
        [
            sys.executable,
            "-m",
            stage_memory.MEMORY,
            "--config",
            cfg,
            "lookup",
            "locked requirement",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert "PS-P1-" in found.stdout


def test_judge_rows_and_lock_by_someone_else(tmp_path, verdicts) -> None:
    cfg = _memory(tmp_path)
    stage = Stage(tmp_path / "dec", "P2")
    stage.open("q", "owner", memory_config=cfg)
    verdicts["x.one"] = "PASS"
    stage.goto("requirements", "owner")
    stage.draft("R", "qwen", 'check = "x.one"\n[inputs]\nsim = "a.json"\ncar = "b.json"\n')
    stage.reason("R", "owner", "judgment", "mine")
    row = stage.lock("R", "owner")
    assert stage_memory.remember_lock(stage, row, "qwen") == 1  # not the owner: unverified
    stage.make_plan("owner")
    stage_handoff.write_handoff(stage)
    stage.approve_plan("owner", stage_handoff.plan_sha256(stage))
    from c5t.decisions.meeting import stage_run

    verdict = stage_run.judge(stage, "owner")
    judge_file = sorted((stage.path / "judge").glob("*/judge.json"))[-1]
    out = stage_memory.remember_judge(stage, verdict, judge_file)
    assert verdict["gate"] == "" and verdict["met"] is False
    assert out == {"added": 2, "try": "fail"}


def test_without_memory_nothing_is_sent(tmp_path, verdicts, monkeypatch) -> None:
    stage = Stage(tmp_path / "dec", "P3")
    stage.open("q", "owner")
    assert stage_memory.first_look(stage) is None
    assert stage_memory.record_try(stage, True, tmp_path / "j.json") == ""
    stage_memory.may_try(stage)
    assert stage_memory._add(stage, [{"id": "x"}], "x.json") == 0
    stage.open  # noqa: B018 (the stage exists)
    bad = Stage(tmp_path / "dec", "P4")
    bad.open("q", "owner", memory_config=str(tmp_path / "missing.toml"))
    with pytest.raises(DecisionsError, match="memory did not take"):
        stage_memory._add(bad, [stage_memory._item(bad, "1", "note", "t")], "m.json")
    with pytest.raises(DecisionsError, match="could not check"):
        stage_memory.may_try(bad)
    with pytest.raises(DecisionsError, match="did not take the try"):
        stage_memory.record_try(bad, False, tmp_path / "j.json")
