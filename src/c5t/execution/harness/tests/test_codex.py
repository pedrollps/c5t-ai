"""Codex bridge against the fake CLI: command line, outcomes, scope check, receipt."""

import json
from pathlib import Path

from c5t.execution.harness import receipt, runner
from c5t.execution.harness.codex import CodexBridge
from c5t.execution.harness.contract import Mode, Status, Task

PROMPT = "Review the eCVT ratio code; do not change anything."


def task(workdir: Path, tmp_path: Path, **kw) -> Task:
    return Task(prompt=PROMPT, workdir=workdir, run_dir=tmp_path / "run", **kw)


def bridge(bin_dir: dict[str, Path]) -> CodexBridge:
    return CodexBridge(exe=str(bin_dir["codex"]))


def test_ok_read_only_run(bin_dir, workdir, tmp_path, record):
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path, model="gpt-5.5"))
    assert result.status is Status.OK
    assert result.answer.startswith("review of: Review the eCVT")
    argv = json.loads((record / "argv.json").read_text("utf-8"))
    assert argv[:4] == ["exec", "--json", "--sandbox", "read-only"]
    assert argv[-1] == "-" and PROMPT not in argv
    assert (record / "prompt.txt").read_text("utf-8") == PROMPT
    r = result.receipt
    assert r["tool"]["version"] == "codex-cli 0.99.0"
    assert r["exit_code"] == 0
    assert r["model"] == {"requested": "gpt-5.5", "reported": None}
    assert r["usage"]["input_tokens"] == 120 and r["usage"]["reasoning_tokens"] == 7
    assert r["session_id"].startswith("0199a213")
    assert r["actions"] == {"command_execution": 1, "agent_message": 1}
    assert r["files"]["modified"] == [] and r["status"] == "OK"


def test_receipt_holds_no_prompt_text_and_verifies(bin_dir, workdir, tmp_path):
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    raw = result.receipt_path.read_text("utf-8")
    assert "eCVT" not in raw
    assert receipt.check(result.receipt_path) == []
    (tmp_path / "run" / "answer.md").write_text("edited")
    assert any("answer.md" in p for p in receipt.check(result.receipt_path))


def test_receipt_self_hash_catches_edit(bin_dir, workdir, tmp_path):
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    data = json.loads(result.receipt_path.read_text("utf-8"))
    data["status"] = "OK" if data["status"] != "OK" else "FAILED"
    result.receipt_path.write_text(json.dumps(data))
    assert any("receipt_sha256" in p for p in receipt.check(result.receipt_path))


def test_api_keys_never_reach_the_tool(bin_dir, workdir, tmp_path, record, monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    env = json.loads((record / "env.json").read_text("utf-8"))
    assert "CODEX_API_KEY" not in env and "OPENAI_API_KEY" not in env
    assert {"CODEX_API_KEY", "OPENAI_API_KEY"} <= set(result.receipt["billing"]["env_removed"])


def test_turn_failed(bin_dir, workdir, tmp_path, scenario):
    scenario("fail")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.FAILED and result.answer == ""
    assert "rate limited" in result.receipt["error"]


def test_not_signed_in(bin_dir, workdir, tmp_path, scenario):
    scenario("nologin")
    assert runner.run(bridge(bin_dir), task(workdir, tmp_path)).status is Status.NOT_SIGNED_IN


def test_timeout_kills_and_reports(bin_dir, workdir, tmp_path, scenario):
    scenario("sleep")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path, timeout_s=1))
    assert result.status is Status.TIMED_OUT and result.receipt["timed_out"] is True


def test_silent_exit_zero_is_indeterminate(bin_dir, workdir, tmp_path, scenario):
    scenario("silent")
    assert runner.run(bridge(bin_dir), task(workdir, tmp_path)).status is Status.INDETERMINATE


def test_read_only_run_that_writes_is_a_violation(bin_dir, workdir, tmp_path, scenario):
    scenario("write")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.SCOPE_VIOLATION and result.answer == ""
    assert result.receipt["files"]["added"] == ["new.txt"]


def test_protected_file_is_a_violation(bin_dir, workdir, tmp_path, scenario):
    scenario("protect")
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.status is Status.SCOPE_VIOLATION
    assert result.receipt["files"]["protected_touched"] == ["criteria.toml"]


def test_missing_cli(workdir, tmp_path):
    result = runner.run(CodexBridge(exe=str(tmp_path / "nope")), task(workdir, tmp_path))
    assert result.status is Status.NOT_INSTALLED and result.receipt_path.is_file()


def test_write_mode_needs_the_hook(bin_dir, workdir, tmp_path, record):
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path, mode=Mode.WRITE))
    assert result.status is Status.HOOK_MISSING
    assert not (record / "argv.json").exists()


def test_write_mode_with_hook(bin_dir, workdir, tmp_path, record, clean_home, scenario, ok_plan):
    scenario("write")
    home = clean_home / ".codex"
    home.mkdir()
    (home / "hooks.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "c5t-hook-shim --harness codex -- c5t-hook",
                                }
                            ]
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
    assert "workspace-write" in json.loads((record / "argv.json").read_text("utf-8"))
    assert result.receipt["hook"]["status"] == "installed"
    assert result.receipt["files"]["added"] == ["new.txt"]


def test_model_from_codex_session_file(bin_dir, workdir, tmp_path, clean_home):
    day = clean_home / ".codex" / "sessions" / "2026" / "12" / "23"
    day.mkdir(parents=True)
    line = {"type": "turn_context", "payload": {"model": "gpt-5.5-codex"}}
    (day / "rollout-2026-12-23T12-00-00-0199a213-81c0-7800-8aa1-bbab2a035a53.jsonl").write_text(
        json.dumps(line) + "\n"
    )
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path))
    assert result.receipt["model"]["reported"] == "gpt-5.5-codex"
    assert result.receipt["native_log"]["sha256"]


def test_bad_task_is_refused_before_running(bin_dir, workdir, tmp_path, record):
    result = runner.run(bridge(bin_dir), task(workdir, tmp_path, model="gpt; rm -rf /"))
    assert result.status is Status.FAILED and "model name" in result.receipt["error"]
    assert not (record / "argv.json").exists()
