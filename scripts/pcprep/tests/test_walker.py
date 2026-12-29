"""The checklist walk: checks run alone, changes wait for a typed yes, and a walk resumes."""

import json

from c5t_pcprep import cli, walker

STEPS = [
    {"id": "look", "title": "Look", "kind": "check", "command": ["probe"]},
    {"id": "inst", "title": "Install", "kind": "run", "command": ["{packs_python}", "-m", "pip"]},
    {"id": "sign", "title": "Sign", "kind": "manual", "note": "yours"},
    {
        "id": "herdr",
        "title": "Herdr",
        "kind": "run",
        "windows": ["ps", "{staging}/a.ps1"],
        "linux": ["bash", "{staging}/a.sh"],
    },
]
VALUES = {"staging": "/S", "packs_python": "/P/py"}


def _walk(tmp_path, answers, codes=None):
    ran, said = [], []
    feed = iter(answers)

    def run(argv):
        ran.append(argv)
        return (codes or {}).get(argv[0], 0)

    walk = walker.Walk(
        STEPS, VALUES, tmp_path / "walk.json", ask=lambda _p: next(feed), run=run, say=said.append
    )
    return walk, ran, said


def test_changes_run_only_after_yes(tmp_path):
    walk, ran, _ = _walk(tmp_path, ["no", "skip", "done", "YES"])
    progress = walk.go()
    assert progress == {"look": "done", "inst": "skipped", "sign": "done", "herdr": "done"}
    assert ran[0] == ["probe"] and ["/P/py", "-m", "pip"] not in ran
    assert ran[-1][0] in ("bash", "ps")


def test_stop_and_resume(tmp_path):
    walk, _, said = _walk(tmp_path, ["stop"])
    assert walk.go() == {"look": "done"}
    assert "Stopped" in said[-1]
    again, ran2, _ = _walk(tmp_path, ["yes", "done", "skip"])
    assert again.go()["inst"] == "done"
    assert ["probe"] not in ran2
    assert json.loads((tmp_path / "walk.json").read_text("utf-8"))["herdr"] == "skipped"


def test_a_failed_step_stops_the_walk(tmp_path):
    walk, _, said = _walk(tmp_path, [], codes={"probe": 2})
    assert walk.go() == {"look": "failed"}
    assert "failed" in said[-1]

    def broken(_argv):
        raise OSError("no such program")

    walk2 = walker.Walk(
        STEPS[:1], VALUES, tmp_path / "w2.json", ask=input, run=broken, say=lambda _t: None
    )
    assert walk2.go() == {"look": "failed"}


def test_commands_per_system():
    assert walker.command_for(STEPS[3], VALUES, "win32") == ["ps", "/S/a.ps1"]
    assert walker.command_for(STEPS[3], VALUES, "linux") == ["bash", "/S/a.sh"]
    assert walker.command_for(STEPS[2], VALUES) == []
    lines = walker.plan(STEPS, VALUES)
    assert "asks for your yes" in lines[1] and "your step" in lines[2]


def test_built_in_steps_are_well_formed():
    steps = walker.load_steps()
    ids = [s["id"] for s in steps]
    assert len(ids) == len(set(ids)) and ids[0] == "pc-check" and ids[-1] == "merge"
    for step in steps:
        assert step["kind"] in ("check", "run", "manual")
        if step["kind"] == "run":
            assert (
                "needs your yes" in step["title"]
                or "approved" in step["title"]
                or "pack" in step["title"]
            )


def test_walk_command_prints_only_without_do(capsys, tmp_path):
    assert cli.main(["walk", "--staging", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Nothing was run" in out and "Merge into main" in out


def test_walk_command_with_do(monkeypatch, tmp_path, capsys):
    steps = tmp_path / "steps.toml"
    steps.write_text(
        '[[step]]\nid = "pc-check"\ntitle = "t"\nkind = "check"\nbuiltin = "pc-check"\n'
        '[[step]]\nid = "m"\ntitle = "m"\nkind = "manual"\n'
    )
    monkeypatch.setattr("builtins.input", lambda _p: "skip")
    argv = ["walk", "--do", "--steps", str(steps), "--state", str(tmp_path / "s.json")]
    assert cli.main(argv) == 0
    assert "should be there" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _p: "stop")
    (tmp_path / "s.json").unlink()
    assert cli.main(argv) == 1
