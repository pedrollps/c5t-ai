"""A worker run from an approved plan stage: the plan's OK carries to the run, the worker writes."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

from c5t.decisions.meeting import stage_work
from c5t.decisions.meeting.cli import main

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec(stage_work.HARNESS) is None, reason="tool_missing: c5t harness"
)

FAKE_CODEX = """
import json, sys
from pathlib import Path
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("codex-cli 0.99.0"); sys.exit(0)
if args[:2] == ["login", "status"]:
    sys.exit(0)
prompt = sys.stdin.read()
cd = Path(args[args.index("--cd") + 1]) if "--cd" in args else Path(".")
(cd / "new.txt").write_text("worker wrote this")
(cd / "prompt-seen.txt").write_text(prompt)
def emit(o): print(json.dumps(o), flush=True)
emit({"type": "thread.started", "thread_id": "0199a213-81c0-7800-8aa1-bbab2a035a53"})
emit({"type": "turn.started"})
emit({"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": "done"}})
emit({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}})
if "--output-last-message" in args:
    Path(args[args.index("--output-last-message") + 1]).write_text("done")
"""
HOOK = {
    "hooks": {
        "PreToolUse": [
            {"hooks": [{"type": "command", "command": "c5t-hook-shim --harness codex -- c5t-hook"}]}
        ]
    }
}


@pytest.fixture
def codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in Codex on PATH with the c5t hook in its hook file; never calls a model."""
    bin_dir, home = tmp_path / "bin", tmp_path / "home"
    bin_dir.mkdir()
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "hooks.json").write_text(json.dumps(HOOK), "utf-8")
    from c5t.core.tests.fixture_tools import python_tool

    python_tool(bin_dir / "codex", FAKE_CODEX)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setenv("C5T_APPROVAL_KEYS", str(home / "no-keys"))
    return home


def _cli(capsys, root: str, *words: str) -> tuple[int, dict]:
    code = main(["--root", root, "stage", *words])
    out, err = capsys.readouterr()
    return code, json.loads(out if code != 2 else err)


def _approved(tmp_path: Path, capsys) -> str:
    root = str(tmp_path / "dec")
    crit = tmp_path / "R.toml"
    crit.write_text('check = "x.one"\ninput = "in.json"\n', "utf-8")
    for words in (
        ["open", "P1", "--question", "add new.txt", "--by", "owner"],
        ["goto", "P1", "requirements", "--by", "owner"],
        ["req", "draft", "P1", "R", "--by", "qwen", "--criterion-file", str(crit)],
        ["req", "why", "P1", "R", "--by", "owner", "--kind", "judgment", "--text", "mine"],
        ["req", "lock", "P1", "R", "--by", "owner"],
        ["make-plan", "P1", "--by", "owner"],
        ["approve-plan", "P1", "--by", "owner"],
    ):
        assert _cli(capsys, root, *words)[0] == 0, words
    return root


def test_the_worker_writes_under_the_carried_ok(tmp_path: Path, codex: Path, capsys) -> None:
    root = _approved(tmp_path, capsys)
    repo = tmp_path / "repo"
    repo.mkdir()
    code, out = _cli(
        capsys, root, "work", "P1", "--by", "owner", "--bridge", "codex", "--workdir", str(repo)
    )
    assert code == 0 and out["status"] == "OK", out
    assert (repo / "new.txt").is_file()
    plan = (tmp_path / "dec" / "stages" / "P1" / "plan-draft.md").read_text("utf-8")
    assert (repo / "prompt-seen.txt").read_text("utf-8") == plan  # the approved plan, as is
    run = Path(out["run"])
    ok = json.loads((run / "plan_ok.json").read_text("utf-8"))
    assert ok["by"] == "owner" and Path(out["receipt"]).is_file()


def test_only_the_owner_and_only_after_approval(tmp_path: Path, codex: Path, capsys) -> None:
    root = _approved(tmp_path, capsys)
    code, err = _cli(
        capsys, root, "work", "P1", "--by", "qwen", "--bridge", "codex", "--workdir", str(tmp_path)
    )
    assert code == 2 and "only owner" in err["error"]
    _cli(capsys, root, "goto", "P1", "requirements", "--by", "owner")  # the approval is gone
    code, err = _cli(
        capsys, root, "work", "P1", "--by", "owner", "--bridge", "codex", "--workdir", str(tmp_path)
    )
    assert code == 2 and "approved plan" in err["error"]


def test_a_registered_approval_method_waits_for_his_signature(
    tmp_path: Path, codex: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = codex / "keys"
    keys.write_text('owner namespaces="c5t-plan" sk-ssh-ed25519@openssh.com AAAA primary\n')
    monkeypatch.setenv("C5T_APPROVAL_KEYS", str(keys))
    root = _approved(tmp_path, capsys)
    code, out = _cli(
        capsys, root, "work", "P1", "--by", "owner", "--bridge", "codex", "--workdir", str(tmp_path)
    )
    assert code == 0 and out["waiting"] == "plan OK" and out["run"] in out["next"]
    assert any("plan sign" in why for why in out["why"])  # the harness's own words
    assert not (Path(out["run"]) / "plan_ok.json").exists()
