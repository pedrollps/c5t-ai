"""Command line: run, check, hook-config, verify."""

import json

from c5t.execution.harness import cli


def test_run_and_verify(bin_dir, workdir, tmp_path, capsys):
    run_dir = tmp_path / "run"
    code = cli.main(
        [
            "run",
            "codex",
            "--exe",
            str(bin_dir["codex"]),
            "--workdir",
            str(workdir),
            "--run-dir",
            str(run_dir),
            "--prompt",
            "check it",
            "--model",
            "gpt-5.5",
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["status"] == "OK"
    assert cli.main(["verify", out["receipt"]]) == 0


def test_run_not_ok_exit_1(bin_dir, workdir, tmp_path, capsys, scenario):
    scenario("error")
    prompt = tmp_path / "p.md"
    prompt.write_text("plan it")
    code = cli.main(
        [
            "run",
            "agy",
            "--exe",
            str(bin_dir["agy"]),
            "--workdir",
            str(workdir),
            "--run-dir",
            str(tmp_path / "run"),
            "--prompt-file",
            str(prompt),
        ]
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["status"] == "FAILED"


def test_check(bin_dir, workdir, capsys):
    code = cli.main(["check", "agy", "--exe", str(bin_dir["agy"]), "--workdir", str(workdir)])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["signed_in"] is True and out["version"] == "agy 1.6.0"
    assert out["hook"]["status"] == "missing"


def test_check_not_signed_in(bin_dir, workdir, capsys, scenario):
    scenario("nologin")
    code = cli.main(["check", "codex", "--exe", str(bin_dir["codex"]), "--workdir", str(workdir)])
    assert code == 1 and json.loads(capsys.readouterr().out)["signed_in"] is False


def test_hook_config_prints_only(capsys, clean_home):
    assert cli.main(["hook-config", "agy", "--shim", "/x/c5t-hook-shim", "--", "c5t-hook"]) == 0
    text = capsys.readouterr().out
    assert "c5t-hook-shim --harness agy -- c5t-hook" in text
    assert not (clean_home / ".gemini").exists()
    assert cli.main(["hook-config", "codex"]) == 2
