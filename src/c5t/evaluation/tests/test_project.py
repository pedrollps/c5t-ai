"""Exercise project continuity and separation of review through the actual stage CLI."""

import pytest

from ..project import Project


def test_discussion(tmp_path):
    p = Project(tmp_path, "CVT", "first")

    def fake(tools, stage, text):
        assert "belt" in text
        return "Consider slip", {"model": {"reported": tools.model}}

    p.stage("note", "owner", "--text=check belt tension")
    p.talk("I think it slips", ask=fake)
    q = Project(tmp_path, "CVT", "first")
    assert q.history()[-1]["text"] == "Consider slip"
    with pytest.raises(ValueError):
        q.talk("review", "first", fake)
    q.talk("review", "second", fake)
    assert q.history()[-1]["by"] == "model/second"
    assert not Project(tmp_path, "other").history()
    with pytest.raises(ValueError):
        Project(tmp_path, "..")


def test_conversation_trial(tmp_path):
    from ..conversation_trial import trial

    def fake(tools, stage, text):
        if "JSON only" in text:
            assert "4.62" in text and "reviewed" in text
            answer = '{"ohm":1500,"peak_mA":3.08}'
        else:
            answer = "reviewed" if stage == "review" else "draft"
        return answer, {"model": {"reported": tools.model}}

    result = trial(tmp_path / "one", "first", "second", fake)
    assert result["numeric_match"] and result["turns"] == 9


def test_gateway_receives_context_and_selects_read_only_author(tmp_path, monkeypatch):
    from ..machines import Machines

    project = Project(tmp_path, "RC", gateway=tmp_path / "gateway.toml")
    project.stage("note", "owner", "--text=47 ohm")
    original = Machines.call

    def route(self, module, *args):
        if module != "execution.gateway":
            return original(self, module, *args)
        assert args[0] == "route" and args[-2] == "--prompt-file"
        assert "47 ohm" in args[-1].read_text("utf-8")
        return {"kind": "worker", "model": "selected"}

    def ask(tools, stage, text):
        assert tools.model == "selected" and stage == "chat"
        assert (tools.root / "route.json").is_file()
        return "proposal", {"model": {"reported": tools.model}}

    monkeypatch.setattr(Machines, "call", route)
    project.talk("Check the resistance", ask=ask)
    assert project.history()[-1]["by"] == "model/selected"


def test_chat_reopens_receipt_notes_in_a_new_process(tmp_path):
    import sys

    from c5t.core.process import run_tool

    config = tmp_path / "memory.toml"
    config.write_text('[memory]\ndb = "m.db"\nreceipts = "chain.jsonl"\n', encoding="utf-8")
    cmd = [
        sys.executable,
        "-m",
        "c5t.evaluation.chat",
        "RC",
        "--root",
        tmp_path,
        "--memory",
        config,
    ]
    notes = ["RC FAIL " + "a" * 64, "RC PASS " + "b" * 64]
    commands = "".join(f"/note {note}\n" for note in notes)
    saved = run_tool(
        cmd, input=commands + "/quit\n", capture_output=True, text=True, check=True, timeout=60
    )
    assert saved.stdout.count("Saved as unverified.") == 2
    opened = run_tool(
        cmd, input="/history\n/quit\n", capture_output=True, text=True, check=True, timeout=60
    )
    assert opened.stdout.index(notes[0]) < opened.stdout.index(notes[1])
    assert all(opened.stdout.count(note) == 1 for note in notes)
