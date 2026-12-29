"""Stand-in for the Codex CLI in tests. Never calls a model.

Behaviour comes from FAKE_SCENARIO: ok, fail, nologin, sleep, write, protect, silent.
FAKE_RECORD (a folder) gets argv.json and env.json so tests can see what the bridge sent.
"""

import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
scenario = os.environ.get("FAKE_SCENARIO", "ok")
record = os.environ.get("FAKE_RECORD")


def emit(obj):
    print(json.dumps(obj), flush=True)


def flag(name):
    return args[args.index(name) + 1] if name in args else None


if args[:1] == ["--version"]:
    print("codex-cli 0.99.0")
    sys.exit(0)
if args[:2] == ["login", "status"]:
    sys.exit(1 if scenario == "nologin" else 0)
assert args[0] == "exec", args
prompt = sys.stdin.read()
if record:
    Path(record, "argv.json").write_text(json.dumps(args), encoding="utf-8")
    Path(record, "env.json").write_text(json.dumps(sorted(os.environ)), encoding="utf-8")
    Path(record, "prompt.txt").write_text(prompt, encoding="utf-8")
workdir = Path(flag("--cd") or ".")
if scenario == "nologin":
    print("Error: Not logged in. Run `codex login`.", file=sys.stderr)
    sys.exit(1)
if scenario == "sleep":
    time.sleep(30)
if scenario == "silent":
    sys.exit(0)
emit({"type": "thread.started", "thread_id": "0199a213-81c0-7800-8aa1-bbab2a035a53"})
emit({"type": "turn.started"})
if scenario == "fail":
    emit({"type": "turn.failed", "error": {"message": "rate limited"}})
    sys.exit(1)
if scenario == "write":
    (workdir / "new.txt").write_text("agent wrote this")
if scenario == "protect":
    (workdir / "criteria.toml").write_text("tolerance = 1.0\n")
emit(
    {
        "type": "item.completed",
        "item": {"id": "item_1", "type": "command_execution", "command": "bash -lc ls"},
    }
)
answer = f"review of: {prompt.strip()[:40]}"
emit({"type": "item.completed", "item": {"id": "item_2", "type": "agent_message", "text": answer}})
emit(
    {
        "type": "turn.completed",
        "usage": {
            "input_tokens": 120,
            "cached_input_tokens": 20,
            "output_tokens": 30,
            "reasoning_output_tokens": 7,
        },
    }
)
last = flag("--output-last-message")
if last:
    Path(last).write_text(answer, encoding="utf-8")
