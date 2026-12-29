"""Pi's scope hook: the extension blocks unless the shim allows, and the shim reads Pi's calls."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.execution.harness import cli, hook_shim
from c5t.execution.harness.pi import hooks as pi_hooks

FAKES = Path(__file__).parent / "fakes"
NODE = shutil.which("node")
ALLOW = [sys.executable, "-c", "import sys; sys.stdin.read(); sys.exit(0)"]
REFUSE = [
    sys.executable,
    "-c",
    "import sys; sys.stdin.read(); print('no', file=sys.stderr); exit(2)",
]
SHIM = [sys.executable, "-m", "c5t.execution.harness.hook_shim"]

WRITE = {"toolName": "write", "toolCallId": "t1", "input": {"path": "src/a.py", "content": "x"}}
BASH = {"toolName": "bash", "toolCallId": "t2", "input": {"command": "pytest -q"}}


def test_normalize_pi_calls():
    call = hook_shim.normalize("pi", {**WRITE, "cwd": "/w", "model": "m", "sessionId": "s"})
    assert call["kind"] == "write" and call["paths"] == ["src/a.py"]
    assert call["harness"] == "pi" and call["session_id"] == "s"
    assert hook_shim.normalize("pi", BASH)["command"] == "pytest -q"
    edit = {"toolName": "edit", "input": {"path": "b.py", "edits": []}}
    assert hook_shim.normalize("pi", edit)["kind"] == "write"
    assert (
        hook_shim.normalize("pi", {"toolName": "grep", "input": {"pattern": "x"}})["kind"] == "read"
    )
    assert hook_shim.normalize("pi", {"toolName": "mcp__fs__x"})["kind"] == "mcp"
    nested = {"toolName": "my_tool", "input": {"file": "c.py"}, "parentToolCallId": "t9"}
    call = hook_shim.normalize("pi", nested)
    assert call["kind"] == "other" and call["paths"] == ["c.py"] and call["parent_call"] == "t9"


def _shim(monkeypatch, capsys, hook, payload):
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    code = hook_shim.main(["--harness", "pi", "--", *hook])
    return code, capsys.readouterr().out


def test_shim_answers_pi_in_json(monkeypatch, capsys, tmp_path):
    code, out = _shim(monkeypatch, capsys, ALLOW, {**WRITE, "cwd": str(tmp_path)})
    assert code == 0 and json.loads(out) == {"decision": "allow"}
    code, out = _shim(monkeypatch, capsys, REFUSE, {**WRITE, "cwd": str(tmp_path)})
    assert code == 0 and json.loads(out)["decision"] == "deny"


def test_shim_bad_pi_command_line_denies_in_pi_format(monkeypatch, capsys):
    code, out = _shim(monkeypatch, capsys, [], "not an object")
    assert code == 0 and json.loads(out)["decision"] == "deny"


def test_render_bakes_in_the_shim_command():
    text = pi_hooks.render("C:\\c5t\\c5t-hook-shim.exe", ["C:\\c5t\\c5t-hook.exe", "--x"])
    assert '["C:\\\\c5t\\\\c5t-hook-shim.exe", "--harness", "pi", "--",' in text
    assert pi_hooks.PLACEHOLDER not in text
    assert text.startswith("// c5t scope hook for Pi")


def test_state(tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    assert pi_hooks.state(tmp_path).status == "missing"
    target = pi_hooks.extension_file()
    target.parent.mkdir(parents=True)
    target.write_text("export default () => {}")
    assert pi_hooks.state(tmp_path).status == "missing"
    target.write_text(pi_hooks.render("c5t-hook-shim", ["c5t-hook"]))
    (tmp_path / ".pi" / "extensions").mkdir(parents=True)
    state = pi_hooks.state(tmp_path)
    assert state.status == "installed" and "C5T_WORKER" in state.warnings[0]


def test_cli_hook_config_and_check_pi(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    assert cli.main(["hook-config", "pi", "--shim", "shim", "--", "hook"]) == 0
    out = capsys.readouterr().out
    assert "c5t-scope.js" in out.splitlines()[0] and '"tool_call"' in out
    assert not (tmp_path / "agent").exists()
    assert cli.main(["check", "pi", "--exe", "pi", "--workdir", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out)["hook"]["status"] == "missing"


# --- the extension itself, run by node with a fake `pi` -------------------------------------


def _fire(tmp_path, ext, event, env=None):
    import os

    done = subprocess.run(
        [NODE, str(FAKES / "run_pi_extension.mjs"), str(ext), json.dumps(event), str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
        env={**os.environ, **(env or {})},
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _direct(tmp_path, script: str) -> Path:
    """An extension whose 'shim' is a tiny python script, to test the JS side alone."""
    path = tmp_path / "c5t-scope.mjs"
    argv = json.dumps([sys.executable, "-c", script])
    text = pi_hooks.template().replace(
        pi_hooks.PLACEHOLDER, f"/* C5T_SHIM_ARGV */ {argv} /* END */"
    )
    path.write_text(text, encoding="utf-8")
    return path


needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")


@needs_node
@pytest.mark.parametrize(
    ("script", "blocked", "reason"),
    [
        ('import sys; sys.stdin.read(); print(\'{"decision": "allow"}\')', False, ""),
        (
            'import sys; sys.stdin.read(); print(\'{"decision": "deny", "reason": "no"}\')',
            True,
            "no",
        ),
        (
            'import sys; sys.stdin.read(); print(\'{"decision": "allow"}\'); sys.exit(1)',
            True,
            "exit 1",
        ),
        ("import sys; sys.stdin.read(); print('allow')", True, "unreadable"),
        ("import sys; sys.stdin.read(); print('{}')", True, "denied"),
        ("import time; time.sleep(30)", True, "no answer"),
    ],
)
def test_extension_fails_closed(tmp_path, script, blocked, reason):
    out = _fire(tmp_path, _direct(tmp_path, script), BASH, {"C5T_HOOK_TIMEOUT_MS": "1500"})
    if blocked:
        assert out["result"]["block"] is True and reason in out["result"]["reason"]
    else:
        assert out["result"] is None


@needs_node
def test_extension_blocks_when_the_shim_is_missing(tmp_path):
    path = tmp_path / "c5t-scope.mjs"
    argv = json.dumps([str(tmp_path / "no-such-shim")])
    text = pi_hooks.template().replace(
        pi_hooks.PLACEHOLDER, f"/* C5T_SHIM_ARGV */ {argv} /* END */"
    )
    path.write_text(text, encoding="utf-8")
    out = _fire(tmp_path, path, BASH)
    assert out["result"]["block"] is True and "did not run" in out["result"]["reason"]


@needs_node
def test_extension_through_the_real_shim(tmp_path, monkeypatch):
    seen = tmp_path / "seen.json"
    echo = [sys.executable, "-c", f"import sys; open({str(seen)!r}, 'w').write(sys.stdin.read())"]
    src = str(Path(__file__).parents[4])
    argv = [*SHIM, "--harness", "pi", "--", *echo]
    path = tmp_path / "c5t-scope.mjs"
    text = pi_hooks.template().replace(
        pi_hooks.PLACEHOLDER, f"/* C5T_SHIM_ARGV */ {json.dumps(argv)} /* END */"
    )
    path.write_text(text, encoding="utf-8")
    env = {"PYTHONPATH": src, "HOME": str(tmp_path / "home")}
    out = _fire(tmp_path, path, WRITE, env)
    assert out["result"] is None
    call = json.loads(seen.read_text("utf-8"))
    assert (
        call["harness"] == "pi" and call["kind"] == "write" and call["model"] == "copilot/gpt-5.5"
    )
    seen.unlink()
    guarded = {"toolName": "write", "input": {"path": ".pi/extensions/evil.ts", "content": ""}}
    out = _fire(tmp_path, path, guarded, env)
    assert out["result"]["block"] is True and "harness config" in out["result"]["reason"]
    assert not seen.exists()


@needs_node
def test_worker_runs_never_trust_the_project(tmp_path):
    ext = _direct(tmp_path, 'import sys; sys.stdin.read(); print(\'{"decision": "allow"}\')')
    assert _fire(tmp_path, ext, BASH, {"C5T_WORKER": "1"})["trust"] == {"trusted": "no"}
    assert _fire(tmp_path, ext, BASH, {"C5T_WORKER": "0"})["trust"] == {"trusted": "undecided"}
