"""The hook shim: payload translation, and a deny on every kind of failure."""

import io
import json
import sys

import pytest

from c5t.execution.harness import hook_shim

ALLOW = [sys.executable, "-c", "import sys; sys.stdin.read(); sys.exit(0)"]
REFUSE = [
    sys.executable,
    "-c",
    "import sys; sys.stdin.read(); print('protected', file=sys.stderr); sys.exit(2)",
]
CRASH = [sys.executable, "-c", "raise SystemExit(1)"]
ECHO = [sys.executable, "-c", "import sys; open(sys.argv[1], 'w').write(sys.stdin.read())"]

CODEX_BASH = {
    "session_id": "s",
    "cwd": "/w",
    "hook_event_name": "PreToolUse",
    "model": "gpt-5.5",
    "tool_name": "Bash",
    "tool_input": {"command": "pytest -q"},
}
CODEX_PATCH = {
    "hook_event_name": "PreToolUse",
    "tool_name": "apply_patch",
    "tool_input": {
        "input": "*** Begin Patch\n*** Update File: src/a.py\n@@\n*** Add File: criteria.toml\n"
    },
}
AGY_WRITE = {
    "hookEventName": "PreToolUse",
    "conversationId": "c",
    "cwd": "/w",
    "modelName": "gemini-3-pro",
    "toolCall": {
        "id": "t",
        "name": "write_to_file",
        "args": {"TargetFile": "/w/criteria.toml", "CodeContent": "x"},
    },
}


def run(monkeypatch, capsys, argv, payload):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    code = hook_shim.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_codex_allow(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, ["--harness", "codex", "--", *ALLOW], CODEX_BASH)
    assert code == 0 and out == ""


def test_codex_deny_is_exit_2(monkeypatch, capsys):
    code, _, err = run(monkeypatch, capsys, ["--harness", "codex", "--", *REFUSE], CODEX_BASH)
    assert code == 2 and "protected" in err


@pytest.mark.parametrize("hook", [CRASH, ["/no/such/hook"], []])
def test_codex_hook_failure_denies(monkeypatch, capsys, hook):
    code, _, _ = run(monkeypatch, capsys, ["--harness", "codex", "--", *hook], CODEX_BASH)
    assert code == 2


def test_agy_deny_is_json_exit_0(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, ["--harness", "agy", "--", *REFUSE], AGY_WRITE)
    assert code == 0 and json.loads(out) == {"decision": "deny", "reason": "protected"}


def test_agy_allow(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, ["--harness", "agy", "--", *ALLOW], AGY_WRITE)
    assert code == 0 and json.loads(out) == {"decision": "allow"}


def test_agy_bad_input_denies(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, ["--harness", "agy", "--", *ALLOW], "not json")
    assert code == 0 and json.loads(out)["decision"] == "deny"


def test_bad_command_line_still_denies_in_agy_format(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, ["--harness", "agy", "--bogus"], AGY_WRITE)
    assert code == 0 and json.loads(out)["decision"] == "deny"


def test_bad_command_line_codex(monkeypatch, capsys):
    code, _, _ = run(monkeypatch, capsys, ["--nonsense"], CODEX_BASH)
    assert code == 2


def test_normalized_call_reaches_the_hook(monkeypatch, capsys, tmp_path):
    seen = tmp_path / "seen.json"
    run(monkeypatch, capsys, ["--harness", "codex", "--", *ECHO, str(seen)], CODEX_PATCH)
    call = json.loads(seen.read_text("utf-8"))
    assert call["schema"] == "c5t.hook.call.v1" and call["kind"] == "write"
    assert call["paths"] == ["criteria.toml", "src/a.py"]


def test_agy_normalize():
    call = hook_shim.normalize("agy", AGY_WRITE)
    assert call["kind"] == "write" and call["paths"] == ["/w/criteria.toml"]
    run_cmd = {"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}
    assert hook_shim.normalize("agy", run_cmd)["command"] == "ls"
    assert hook_shim.normalize("agy", {"toolCall": {"name": "mcp_x"}})["kind"] == "mcp"


def test_codex_normalize_bash_and_mcp():
    assert hook_shim.normalize("codex", CODEX_BASH)["command"] == "pytest -q"
    assert hook_shim.normalize("codex", {"tool_name": "mcp__fs__read"})["kind"] == "mcp"


def test_log_line(monkeypatch, capsys, tmp_path):
    log = tmp_path / "hook.log"
    run(monkeypatch, capsys, ["--harness", "codex", "--log", str(log), "--", *REFUSE], CODEX_BASH)
    line = json.loads(log.read_text("utf-8"))
    assert line["decision"] == "deny" and line["tool"] == "Bash"
