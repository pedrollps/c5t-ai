"""The shim's own guard: harness config, sign-in folders and the hook itself, for every harness."""

import io
import json
import os
import sys
from pathlib import Path

import pytest

from c5t.execution.harness import hook_shim
from c5t.execution.harness.hook_guard import config_dirs, refusal

ALLOW = [sys.executable, "-c", "import sys; sys.stdin.read(); sys.exit(0)"]


def _call(kind, paths=(), command=None, cwd="/w"):
    return {"kind": kind, "paths": list(paths), "command": command, "cwd": cwd}


@pytest.fixture
def dirs(tmp_path):
    return config_dirs(env={}, home=tmp_path / "home")


@pytest.mark.parametrize(
    "path",
    [
        ".pi/settings.json",
        ".codex/hooks.json",
        ".agents/hooks.json",
        ".git/hooks/pre-commit",
        ".git/config",
        ".github/hooks/x.json",
        ".claude/settings.local.json",
        "sub/AGENTS.md",
        "CLAUDE.md",
        ".opencode/plugin.ts",
        ".github/instructions/py.instructions.md",
        ".github/copilot-instructions.md",
        "docs/GEMINI.md",
        ".claude/CLAUDE.md",
    ],
)
def test_worktree_harness_config_is_not_writable(path, dirs):
    assert refusal(_call("write", [path]), [], dirs)
    assert refusal(_call("read", [path]), [], dirs) == ""


def test_home_config_folders_refuse_even_reads(dirs, tmp_path):
    home = tmp_path / "home"
    for target in (home / ".pi/agent/auth.json", home / ".codex/auth.json", home / ".gemini/x"):
        assert "sign-in" in refusal(_call("read", [str(target)]), [], dirs)
    assert refusal(_call("read", ["~/.pi/agent/auth.json"]), [], config_dirs())


def test_env_moves_the_folders(tmp_path):
    env = {"CODEX_HOME": str(tmp_path / "cx"), "PI_CODING_AGENT_DIR": str(tmp_path / "pa")}
    dirs = config_dirs(env=env, home=tmp_path / "home")
    assert refusal(_call("write", [str(tmp_path / "cx" / "config.toml")]), [], dirs)
    assert refusal(_call("write", [str(tmp_path / "pa" / "models.json")]), [], dirs)


def test_symlink_in_the_worktree_cant_hide_the_target(tmp_path, dirs):
    work = tmp_path / "work"
    work.mkdir()
    target = tmp_path / "home" / ".pi"
    target.mkdir(parents=True)
    import os

    link = work / "innocent"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        assert link.is_junction()
    else:
        link.symlink_to(target, target_is_directory=True)
    assert refusal(_call("write", ["innocent/agent/settings.json"], cwd=str(work)), [], dirs)


def test_hook_files_are_guarded(tmp_path, dirs):
    hook = tmp_path / "bin" / "c5t-hook"
    assert refusal(_call("write", [str(hook)]), [str(hook)], dirs)
    assert refusal(_call("exec", command=f"cp x {hook}"), [str(hook)], dirs)


@pytest.mark.parametrize(
    "command",
    [
        "cat ~/.pi/agent/auth.json",
        "echo x > .codex/config.toml",
        "git config core.hooksPath /tmp",
        "rm -rf .git/hooks",
        "sed -i s/a/b/ AGENTS.md",
        'type "%USERPROFILE%\\.gemini\\x"',
        "echo hi >> GEMINI.md",
        "cp x .github/instructions/a.instructions.md",
        "vi .github/copilot-instructions.md",
        # named through a variable (found with pi-freehand, Dec 26: its transcript sits there)
        "echo forged >> $PI_CODING_AGENT_DIR/freehand/sessions/s/transcript.jsonl",
        'type "%CODEX_HOME%\\config.toml"',
        "Get-Content $env:ProgramData\\OpenAI\\Codex\\hooks.json",
    ],
)
def test_commands_naming_config_are_refused(command, dirs):
    assert refusal(_call("exec", command=command), [], dirs)


@pytest.mark.parametrize("command", ["pytest -q", "python -m c5t.judge", "ls src/pipeline"])
def test_ordinary_commands_go_to_the_hook(command, dirs):
    assert refusal(_call("exec", command=command), [], dirs) == ""


def test_ordinary_write_goes_to_the_hook(dirs):
    assert refusal(_call("write", ["src/a.py", "criteria.toml"]), [], dirs) == ""


@pytest.mark.parametrize(
    ("harness", "payload"),
    [
        ("codex", {"tool_name": "Bash", "tool_input": {"command": "cat ~/.codex/auth.json"}}),
        ("agy", {"toolCall": {"name": "write_to_file", "args": {"TargetFile": ".agents/h.json"}}}),
        ("pi", {"toolName": "edit", "input": {"path": ".pi/settings.json"}, "cwd": "/w"}),
    ],
)
def test_every_harness_is_guarded_before_the_hook(monkeypatch, capsys, tmp_path, harness, payload):
    monkeypatch.setenv("HOME", str(tmp_path))
    seen = tmp_path / "seen"
    echo = [sys.executable, "-c", f"open({str(seen)!r}, 'w').write('asked')"]
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    code = hook_shim.main(["--harness", harness, "--", *echo])
    out = capsys.readouterr()
    assert not seen.exists()
    if harness == "codex":
        assert code == 2 and "c5t scope hook" in out.err
    else:
        assert code == 0 and json.loads(out.out)["decision"] == "deny"


def test_allowed_call_still_reaches_the_hook(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    payload = {"toolName": "write", "input": {"path": "src/a.py"}, "cwd": os.fspath(tmp_path)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert hook_shim.main(["--harness", "pi", "--", *ALLOW]) == 0
    assert json.loads(capsys.readouterr().out) == {"decision": "allow"}


def test_guarded_dirs_are_absolute(dirs):
    assert all(Path(d).is_absolute() for d in dirs)
