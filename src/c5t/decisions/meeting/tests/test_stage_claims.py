"""Claims carry one of three marks; an extrapolation that doesn't make sense is blocked."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.decisions.meeting import machine_calls, stage_handoff
from c5t.decisions.meeting.cli import main
from c5t.decisions.meeting.errors import DecisionsError
from c5t.decisions.meeting.plan_stage import Stage

ANSWERS = {
    "ok.ref": ("PASS", {"reference": {"kind": "closed_form"}}),
    "ok.noref": ("PASS", {}),
    "bad.fail": ("FAIL", {"reference": {"kind": "closed_form"}}),
}


@pytest.fixture
def fake_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(argv, folder, tool=None):
        folder.mkdir(parents=True, exist_ok=True)
        tool = tool or machine_calls.allowed(argv)
        status, evidence = ANSWERS.get(argv[1], ("", {}))
        if tool.machine != "verification":
            status, evidence = "", {}
        printed = {"status": status, "evidence": evidence} if status else None
        return {
            "machine": tool.machine,
            "argv": argv,
            "exit": 0,
            "status": status,
            "json": printed,
            "stderr_tail": "",
        }

    monkeypatch.setattr(machine_calls, "run", run)


def _stage(tmp_path: Path) -> Stage:
    stage = Stage(tmp_path / "root", "P1")
    stage.open("How late may the belt re-engage?", "owner")
    for check in ("ok.ref", "ok.noref", "bad.fail", "ok.ref", "ok.ref", "ok.ref"):  # turns 1-6
        stage.ask("luna", ["c5t-check", check, "--input", "in.json"])
    stage.ask("qwen", ["c5t-search", "find", "belt re-engage time"])  # turn 7
    stage.ask("qwen", ["c5t-search", "web", "belt re-engage time"])  # turn 8
    return stage


def _claim(**kw: object) -> dict:
    base = {
        "by": "qwen",
        "text": "a claim",
        "value": None,
        "unit": "",
        "cite": "",
        "turn": 0,
        "rests_on": [],
        "sense": {},
    }
    return base | kw


@pytest.mark.usefixtures("fake_checks")
def test_sourced_and_checked(tmp_path) -> None:
    stage = _stage(tmp_path)
    assert stage.claim(_claim(id="S1", mark="sourced", cite="Ogata p. 232"))["state"] == "usable"
    row = stage.claim(_claim(id="S2", mark="sourced", turn=7))
    assert row["source"] == {"turn": 7, "cite": ""}
    row = stage.claim(_claim(id="C1", mark="checked", turn=1, value=0.5, unit="s"))
    assert row["check"] == {"turn": 1, "status": "PASS", "reference": {"kind": "closed_form"}}
    for kw, why in [
        ({"id": "X", "mark": "sourced"}, "page or dataset"),
        ({"id": "X", "mark": "checked"}, "points at the check"),
        ({"id": "X", "mark": "checked", "turn": 2}, "against a reference"),
        ({"id": "X", "mark": "checked", "turn": 3}, "against a reference"),
        ({"id": "X", "mark": "checked", "turn": 7}, "not a verification"),
        ({"id": "X", "mark": "sourced", "turn": 8}, "below papers and books"),
        ({"id": "S1", "mark": "sourced", "cite": "c"}, "taken"),
        ({"id": "X", "mark": "guess"}, "one of the marks"),
    ]:
        with pytest.raises(DecisionsError, match=why):
            stage.claim(_claim(**kw))


@pytest.mark.usefixtures("fake_checks")
def test_extrapolation_usable_only_when_it_makes_sense(tmp_path) -> None:
    stage = _stage(tmp_path)
    stage.claim(_claim(id="C1", mark="checked", turn=1, value=0.5, unit="s"))
    sense = {"units": 4, "balance": 5, "limits": 6}
    good = stage.claim(
        _claim(id="E1", mark="extrapolated", value=0.8, unit="s", rests_on=["C1"], sense=sense)
    )
    assert good["state"] == "usable" and good["why"] == []
    bad = stage.claim(
        _claim(
            id="E2",
            mark="extrapolated",
            value=9.0,
            unit="s",
            rests_on=["C1"],
            sense={"units": 4, "balance": 3},
        )
    )
    assert bad["state"] == "blocked"
    assert bad["why"] == [
        "balance check says FAIL",
        "no limits check",
        "1.3 orders of magnitude from C1",
    ]
    for value, unit, why in [(None, "s", "no number"), (0.4, "ms", "unit"), (-0.4, "s", "by size")]:
        row = stage.claim(
            _claim(
                id=f"E-{unit}-{value}",
                mark="extrapolated",
                value=value,
                unit=unit,
                rests_on=["C1"],
                sense=sense,
            )
        )
        assert row["state"] == "blocked" and why in row["why"][0]
    for kw, why in [
        ({"rests_on": []}, "rests on"),
        ({"rests_on": ["E1"]}, "sourced or checked"),
        ({"rests_on": ["nope"]}, "rests on"),
    ]:
        with pytest.raises(DecisionsError, match=why):
            stage.claim(_claim(id="E9", mark="extrapolated", **kw))
    assert {c["id"]: c["state"] for c in stage.status()["claims"]}["E2"] == "blocked"
    draft = stage_handoff.render_draft(stage)
    assert "E2 [extrapolated, blocked]" in draft and "no limits check" in draft


@pytest.mark.usefixtures("fake_checks")
def test_lab_data_confirms_an_extrapolation(tmp_path) -> None:
    stage = _stage(tmp_path)
    stage.claim(_claim(id="C1", mark="checked", turn=1, value=0.5, unit="s"))
    stage.claim(
        _claim(
            id="E1",
            mark="extrapolated",
            value=0.8,
            unit="s",
            rests_on=["C1"],
            sense={"units": 4, "balance": 5, "limits": 6},
        )
    )
    for claim, turn, why in [
        ("C1", 1, "not an extrapolated"),
        ("E1", 3, "PASSED"),
        ("E1", 2, "PASSED"),
        ("E1", 99, "no turn 99"),
    ]:
        with pytest.raises(DecisionsError, match=why):
            stage.confirm(claim, "owner", turn)
    row = stage.confirm("E1", "owner", 1)
    assert row["mark"] == "checked" and row["history"][0]["mark"] == "extrapolated"


def _assert_checked_claim(cli) -> None:
    assert (
        cli(
            "claim",
            "add",
            "P1",
            "C1",
            "--by",
            "luna",
            "--mark",
            "checked",
            "--text",
            "t",
            "--turn",
            "1",
            "--value",
            "2",
            "--unit",
            "s",
        )[0]
        == 0
    )


def _assert_extrapolated_claim(cli) -> None:
    code, row = cli(
        "claim",
        "add",
        "P1",
        "E1",
        "--by",
        "qwen",
        "--mark",
        "extrapolated",
        "--text",
        "t",
        "--value",
        "3",
        "--unit",
        "s",
        "--rests-on",
        "C1",
        "--sense",
        "units=1",
        "--sense",
        "balance=1",
        "--sense",
        "limits=1",
    )
    assert code == 0 and row["state"] == "usable"


@pytest.mark.usefixtures("fake_checks")
def test_command_line(tmp_path, capsys) -> None:
    root = str(tmp_path / "dec")

    def cli(*words: str) -> tuple[int, dict]:
        code = main(["--root", root, "stage", *words])
        out, err = capsys.readouterr()
        return code, json.loads(out if code != 2 else err)

    assert cli("open", "P1", "--question", "q", "--by", "owner")[0] == 0
    cli("ask", "P1", "--by", "luna", "--", "c5t-check", "ok.ref", "--input", "x")
    _assert_checked_claim(cli)
    _assert_extrapolated_claim(cli)
    code, err = cli(
        "claim",
        "add",
        "P1",
        "E2",
        "--by",
        "qwen",
        "--mark",
        "extrapolated",
        "--text",
        "t",
        "--rests-on",
        "C1",
        "--sense",
        "units",
    )
    assert code == 2 and "NAME=TURN" in err["error"]
    code, row = cli("claim", "confirm", "P1", "E1", "--by", "owner", "--turn", "1")
    assert code == 0 and row["mark"] == "checked"
