"""Antigravity bridge against the fake CLI: stream-json in/out, read-only settings, outcomes."""

import json
from pathlib import Path

from c5t.execution.harness import runner
from c5t.execution.harness.agy import AgyBridge
from c5t.execution.harness.contract import Mode, Status, Task

PROMPT = "Plan the FX-RC filter check. Read only."


def task(workdir: Path, tmp_path: Path, **kw) -> Task:
    return Task(prompt=PROMPT, workdir=workdir, run_dir=tmp_path / "run", **kw)


def bridge(bin_dir: dict[str, Path], **kw) -> AgyBridge:
    return AgyBridge(exe=str(bin_dir["agy"]), **kw)


def test_ok_plan_run(bin_dir, workdir, tmp_path, record):
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.OK
    assert result.answer == f"plan for: {PROMPT[:40]}"
    argv = json.loads((record / "argv.json").read_text("utf-8"))
    assert argv[:4] == ["--input-format", "stream-json", "--output-format", "stream-json"]
    assert "--sandbox" in argv and PROMPT not in argv
    settings = json.loads((record / "settings.json").read_text("utf-8"))
    assert settings["agentMode"] == "plan" and settings["toolPermission"] == "strict"
    assert "write_file(*)" in settings["permissions"]["deny"]
    assert "command(*)" in settings["permissions"]["deny"]
    r = result.receipt
    assert r["tool"]["version"] == "agy 1.6.0"
    assert r["model"]["reported"] == "gemini-3-pro"
    assert r["session_id"] == "conv-1" and r["tool_status"] == "SUCCESS"
    assert r["usage"] == {
        "input_tokens": 50,
        "cached_input_tokens": 5,
        "output_tokens": 10,
        "reasoning_tokens": 4,
    }
    assert r["actions"] == {"read_file": 1}


def test_auto_update_off_and_keys_removed(bin_dir, workdir, tmp_path, record, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    runner.run(bridge(bin_dir), task(workdir, tmp_path))
    env = json.loads((record / "env.json").read_text("utf-8"))
    assert "AGY_CLI_DISABLE_AUTO_UPDATE" in env and "GEMINI_API_KEY" not in env


def test_prompt_in_argv_fallback(bin_dir, workdir, tmp_path, record):
    result = runner.run(bridge(bin_dir, prompt_in_argv=True), task(workdir, tmp_path))
    assert result.status is Status.OK
    assert json.loads((record / "argv.json").read_text("utf-8"))[:2] == ["-p", PROMPT]


def test_error_status(bin_dir, workdir, tmp_path, scenario):
    scenario("error")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.FAILED and "boom" in result.receipt["error"]


def test_waiting_is_failed(bin_dir, workdir, tmp_path, scenario):
    scenario("waiting")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.FAILED and "WAITING" in result.receipt["error"]


def test_silent_exit_zero_is_indeterminate(bin_dir, workdir, tmp_path, scenario):
    scenario("silent")
    assert runner.run(bridge(bin_dir), task(workdir, tmp_path)).status is Status.INDETERMINATE


def test_not_signed_in(bin_dir, workdir, tmp_path, scenario):
    scenario("nologin")
    assert runner.run(bridge(bin_dir), task(workdir, tmp_path)).status is Status.NOT_SIGNED_IN


def test_write_in_plan_mode_is_a_violation(bin_dir, workdir, tmp_path, scenario):
    scenario("write")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.SCOPE_VIOLATION


def test_soft_denied_tools_are_counted(bin_dir, workdir, tmp_path, scenario):
    scenario("denied")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.OK and result.receipt["denied_tools"] == 1


def test_write_mode_settings_deny_protected(
    bin_dir, workdir, tmp_path, record, clean_home, ok_plan
):
    cfg = clean_home / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "hooks.json").write_text(
        json.dumps(
            {
                "c5t-scope": {
                    "PreToolUse": [
                        {
                            "matcher": ".*",
                            "hooks": [
                                {"type": "command", "command": "c5t-hook-shim --harness agy"}
                            ],
                        }
                    ]
                }
            }
        )
    )
    result = runner.run(
        bridge(bin_dir), task(workdir, tmp_path, mode=Mode.WRITE, plan_folder=ok_plan)
    )
    assert result.status is Status.OK
    deny = json.loads((record / "settings.json").read_text("utf-8"))["permissions"]["deny"]
    assert f"write_file({workdir / 'criteria.toml'})" in deny
    assert "write_file(*)" not in deny
