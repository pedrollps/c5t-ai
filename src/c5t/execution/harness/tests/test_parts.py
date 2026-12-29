"""Shared parts: protected paths, snapshots, process safety, hook files, receipts."""

import json
import sys

from c5t.execution.harness import hook_config, process, protected, snapshot
from c5t.execution.harness.agy import hooks as agy_hooks
from c5t.execution.harness.codex import hooks as codex_hooks
from c5t.execution.harness.contract import Task

PATS = (*protected.BASE, *protected.GIT_EXTRA, *protected.CODEX_EXTRA, *protected.AGY_EXTRA)


def test_protected_matching():
    assert protected.is_protected("criteria.toml", PATS)
    assert protected.is_protected("fixtures/fx_rc/criteria.toml", PATS)
    assert protected.is_protected("fixtures/fx_rc/mutants/gap.json", PATS)
    assert protected.is_protected(".claude/settings.local.json", PATS)
    assert protected.is_protected(".codex/hooks.json", PATS)
    assert protected.is_protected(".agents/hooks.json", PATS)
    assert protected.is_protected(".git/hooks/pre-commit", PATS)
    assert protected.is_protected("./.github/hooks/x.json", PATS)
    assert not protected.is_protected("src/model.py", PATS)
    assert not protected.is_protected("docs/criteria.md", PATS)


def test_snapshot_sees_add_modify_remove(tmp_path):
    (tmp_path / "a.txt").write_text("1")
    (tmp_path / "b.txt").write_text("2")
    before = snapshot.take(tmp_path, PATS)
    (tmp_path / "a.txt").write_text("changed")
    (tmp_path / "b.txt").unlink()
    (tmp_path / "c.txt").write_text("3")
    changes = snapshot.compare(before, snapshot.take(tmp_path, PATS))
    assert changes.as_dict() == {"added": ["c.txt"], "removed": ["b.txt"], "modified": ["a.txt"]}


def test_snapshot_skips_run_folder_but_watches_venv_and_git_hooks(tmp_path):
    run_dir, venv, hooks = tmp_path / "run", tmp_path / ".venv", tmp_path / ".git" / "hooks"
    for d in (run_dir, venv, hooks):
        d.mkdir(parents=True)
    before = snapshot.take(tmp_path, PATS, skip_paths=[run_dir])
    (run_dir / "events.jsonl").write_text("{}")
    (venv / "evil.pth").write_text("x")
    (hooks / "pre-commit").write_text("x")
    (tmp_path / ".git" / "objects").mkdir()
    (tmp_path / ".git" / "objects" / "ab").write_text("x")
    after = snapshot.take(tmp_path, PATS, skip_paths=[run_dir])
    assert snapshot.compare(before, after).added == (".git/hooks/pre-commit", ".venv/evil.pth")


def test_child_env_strips_secrets(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("GH_TOKEN", "x")
    monkeypatch.setenv("MY_PASSWORD", "x")
    env, removed = process.child_env({"EXTRA": "1"})
    assert {"OPENAI_API_KEY", "GH_TOKEN", "MY_PASSWORD"} <= set(removed)
    assert "OPENAI_API_KEY" not in env and env["EXTRA"] == "1" and "PATH" in env


def test_cmd_launcher_refuses_risky_args():
    assert process.argv_problem(["C:/npm/codex.cmd", "exec", "a & del x"])
    assert process.argv_problem(["codex.CMD", "--model", '"x"'])
    assert process.argv_problem(["C:/npm/codex.cmd", "exec", "--json", "-"]) == ""
    assert process.argv_problem(["/usr/bin/codex", "a & b"]) == ""


def test_run_reports_could_not_start(tmp_path):
    done = process.run(
        [str(tmp_path / "missing")],
        stdin_text="",
        cwd=tmp_path,
        env={},
        stdout_path=tmp_path / "o",
        stderr_path=tmp_path / "e",
        timeout_s=5,
    )
    assert done.exit_code is None and "could not start" in done.error


def test_probes(tmp_path):
    env, _ = process.child_env()
    assert process.first_line([sys.executable, "-c", "print('v 1')"], tmp_path, env) == "v 1"
    assert process.first_line([sys.executable, "-c", "raise SystemExit(3)"], tmp_path, env) == ""
    assert process.exit_code([str(tmp_path / "nope")], tmp_path, env) == -1


def test_rendered_hook_entries_are_detected(tmp_path):
    for render, name in ((codex_hooks.render, "c.json"), (agy_hooks.render, "a.json")):
        path = tmp_path / name
        path.write_text(render("/opt/c5t/c5t-hook-shim", ["/opt/c5t/hook", "--fast"]))
        assert hook_config.has_shim(path)


def test_narrow_matcher_does_not_count(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "Bash", "hooks": [{"command": "c5t-hook-shim --harness codex"}]}
                    ]
                }
            }
        )
    )
    assert not hook_config.has_shim(path)
    path.write_text("not json")
    assert not hook_config.has_shim(path)


def test_worktree_hook_files_only_warn(tmp_path):
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "hooks.json").write_text(codex_hooks.render("c5t-hook-shim", ["h"]))
    state = codex_hooks.state(tmp_path)
    assert state.status == "missing" and any(".codex/hooks.json" in w for w in state.warnings)


def test_task_problems(tmp_path):
    bad = Task(prompt=" ", workdir=tmp_path / "x", run_dir=tmp_path, model="a b", timeout_s=0)
    assert len(bad.problems()) == 4
