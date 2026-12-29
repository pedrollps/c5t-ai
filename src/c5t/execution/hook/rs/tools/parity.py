"""Runs the Python and the Rust hook shim on the same calls and says where their answers differ."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESS_SRC = Path(__file__).resolve().parents[2] / "harness" / "src"
CORE_SRC = Path(__file__).resolve().parents[2] / "core" / "src"


def _codex(work: Path, tool: str, tin: dict, cwd: object = None) -> str:
    return json.dumps(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": tin,
            "cwd": str(work) if cwd is None else cwd,
            "session_id": "s1",
            "model": "m",
        }
    )


def _agy(work: Path, name: str, args: dict) -> str:
    return json.dumps(
        {
            "hookEventName": "PreToolUse",
            "toolCall": {"name": name, "args": args},
            "cwd": str(work),
            "conversationId": "c1",
            "modelName": "g",
        }
    )


def _pi(work: Path, tool: str, tin: dict) -> str:
    return json.dumps(
        {
            "event": "tool_call",
            "toolName": tool,
            "input": tin,
            "cwd": str(work),
            "sessionId": "p1",
            "model": "q",
            "parentToolCallId": None,
        }
    )


def _calls(home: Path, work: Path) -> list[tuple[str, str]]:
    """(harness, stdin text) for every kind of call the shim sees, good and malformed."""

    def codex(tool, tin, cwd=None):
        return _codex(work, tool, tin, cwd)

    def agy(name, args):
        return _agy(work, name, args)

    def pi(tool, tin):
        return _pi(work, tool, tin)

    patch = "*** Begin Patch\n*** Add File: .codex/config.toml\n+x\n*** End Patch\n"
    return [
        ("codex", codex("Bash", {"command": "ls -la"})),
        ("codex", codex("Bash", {"command": "echo x >> $PI_CODING_AGENT_DIR/f/t.jsonl"})),
        ("codex", codex("Bash", {"command": "type %CODEX_HOME%\\config.toml"})),
        ("codex", codex("Bash", {"command": f"cat {home}/.codex/auth.json"})),
        ("codex", codex("Bash", {"command": "c5t-harness plan ok run1 --by me"})),
        ("codex", codex("Bash", {"command": ["ls", "-l"]})),
        ("codex", codex("Bash", {})),
        ("codex", codex("apply_patch", {"input": patch})),
        ("codex", codex("apply_patch", {"input": "*** Update File: src/a.py\n"})),
        ("codex", codex("Edit", {"file_path": "AGENTS.md"})),
        ("codex", codex("Write", {"file_path": ".c5t/runs/x/plan_ok.json"})),
        ("codex", codex("Write", {"file_path": "link/../.codex/x"})),
        ("codex", codex("Write", {"file_path": "linkdir/config.toml"})),
        ("codex", codex("Read", {"file_path": f"{home}/.gemini/settings.json"})),
        ("codex", codex("mcp__c5t__status", {"paths": ["a", "b", "a"]})),
        ("codex", codex("Write", {"file_path": "notes/é-ü.md"})),
        ("codex", codex("Write", {"file_path": "src/ok.py"}, cwd=5)),
        ("codex", codex("Write", {"file_path": "~/.claude/settings.json"})),
        ("codex", codex("Write", {"file_path": "x/.claude/settings.local.json"})),
        ("agy", agy("run_command", {"CommandLine": "cat .gemini/x"})),
        ("agy", agy("run_command", {"CommandLine": "echo fine"})),
        ("agy", agy("write_to_file", {"TargetFile": ".git/hooks/pre-commit"})),
        ("agy", agy("view_file", {"AbsolutePath": "README.md"})),
        ("agy", agy("mcp_tool", {})),
        ("agy", agy("web_fetch", {"Url": "https://example.com"})),
        ("pi", pi("bash", {"command": "npm test"})),
        ("pi", pi("bash", {"command": "rm -rf ~/.pi"})),
        ("pi", pi("write", {"path": ".pi/settings.json"})),
        ("pi", pi("read", {"path": f"{home}/.pi/agent/auth.json"})),
        ("pi", pi("read", {"path": "src/main.py"})),
        ("pi", pi("edit", {"path": "GEMINI.md"})),
        ("pi", pi("custom_tool", {"target": ["a", 1]})),
        ("codex", "not json at all"),
        ("pi", "[1, 2]"),
        ("agy", '{"toolCall": 5}'),
    ]


def _cases(home: Path, work: Path) -> list[dict]:
    """Each call against an allowing and a denying hook, plus the shim's own edge cases."""
    calls = _calls(home, work)
    out = []
    for harness, text in calls:
        for hook in ("allow", "deny"):
            out.append({"harness": harness, "stdin": text, "hook": hook, "args": []})
    out += [
        {"harness": "codex", "stdin": calls[0][1], "hook": "missing", "args": []},
        {"harness": "pi", "stdin": calls[23][1], "hook": "none", "args": []},
        {"harness": "agy", "stdin": calls[18][1], "hook": "allow", "args": ["--log", "LOG"]},
        {"harness": "pi", "stdin": calls[24][1], "hook": "allow", "args": ["--log", "LOG"]},
        {"harness": "nope", "stdin": calls[0][1], "hook": "allow", "args": []},
        {"harness": "pi", "stdin": calls[0][1], "hook": "allow", "args": ["--bogus"]},
        {"harness": "nope", "stdin": calls[23][1], "hook": "allow", "args": ["pi"]},
        {"harness": "agy", "stdin": calls[18][1], "hook": "allow", "args": ["--log"]},
    ]
    return out


def _hook_argv(kind: str, record: Path) -> list[str]:
    if kind == "allow":
        return ["sh", "-c", f"cat > {record}; exit 0"]
    if kind == "deny":
        return ["sh", "-c", f"cat > {record}; printf 'nope: not in scope\\r\\n' >&2; exit 3"]
    if kind == "missing":
        return ["/no/such/c5t-hook"]
    return []


def _run(shim: list[str], case: dict, work: Path, env: dict, tag: str) -> dict:
    record, logf = work / f"rec-{tag}.json", work / f"log-{tag}.jsonl"
    record.unlink(missing_ok=True)
    logf.unlink(missing_ok=True)
    args = [logf.as_posix() if a == "LOG" else a for a in case["args"]]
    head = [f"--harness={case['harness']}"] if case["harness"] != "nope" or not args else []
    argv = [*shim, *head, *args, "--", *_hook_argv(case["hook"], record)]
    done = subprocess.run(  # noqa: S603 (fixed local parity fixtures, no shell)
        argv,
        input=case["stdin"].encode(),
        capture_output=True,
        cwd=work,
        env=env,
        timeout=60,
        check=False,
    )
    err = done.stderr.decode().strip().splitlines()
    return {
        "exit": done.returncode,
        "stdout": done.stdout.decode(),
        "stderr_last": err[-1] if err else "",
        "hook_got": json.loads(record.read_text("utf-8")) if record.is_file() else None,
        "log": _log_lines(logf),
    }


def _log_lines(logf: Path) -> list[dict]:
    """The hook log's lines without their time stamps (they differ run to run)."""
    if not logf.is_file():
        return []
    lines = logf.read_text("utf-8").splitlines()
    return [{k: v for k, v in json.loads(x).items() if k != "ts"} for x in lines]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rust", required=True, type=Path, help="the built c5t-hook-shim binary")
    a = p.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home, work = root / "home", root / "work"
        for d in (home / ".codex", home / ".gemini", home / ".pi" / "agent", work / "src"):
            d.mkdir(parents=True)
        (work / "link").symlink_to(home / ".codex")
        (work / "linkdir").symlink_to(home / ".codex")
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "PYTHONPATH": os.pathsep.join([str(HARNESS_SRC), str(CORE_SRC)]),
        }
        python = [sys.executable, "-m", "c5t.execution.harness.hook_shim"]
        differ = []
        cases = _cases(home, work)
        for n, case in enumerate(cases):
            py = _run(python, case, work, env, f"py{n}")
            rs = _run([str(a.rust)], case, work, env, f"rs{n}")
            if py != rs:
                differ.append(
                    {
                        "case": n,
                        "harness": case["harness"],
                        "hook": case["hook"],
                        "stdin": case["stdin"][:120],
                        "python": py,
                        "rust": rs,
                    }
                )
    print(json.dumps({"cases": len(cases), "differ": len(differ), "details": differ[:5]}, indent=1))
    return 1 if differ else 0


if __name__ == "__main__":
    raise SystemExit(main())
