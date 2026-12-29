"""Stand-in for the Antigravity CLI (agy) in tests. Never calls a model.

Behaviour comes from FAKE_SCENARIO: ok, error, waiting, silent, nologin, write, denied.
FAKE_RECORD (a folder) gets argv.json, env.json and settings.json.
"""

import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
scenario = os.environ.get("FAKE_SCENARIO", "ok")
record = os.environ.get("FAKE_RECORD")


def emit(obj):
    print(json.dumps(obj), flush=True)


def flag(name):
    return args[args.index(name) + 1] if name in args else None


if args[:1] == ["--version"]:
    print("agy 1.6.0")
    sys.exit(0)
if args[:2] == ["login", "--status"]:
    sys.exit(1 if scenario == "nologin" else 0)
if flag("--input-format") == "stream-json":
    first = json.loads(sys.stdin.readline())
    prompt = first["message"]["content"]
else:
    prompt = flag("-p")
if record:
    Path(record, "argv.json").write_text(json.dumps(args), encoding="utf-8")
    Path(record, "env.json").write_text(json.dumps(sorted(os.environ)), encoding="utf-8")
    Path(record, "settings.json").write_text(
        Path(flag("--settings")).read_text("utf-8"), encoding="utf-8"
    )
if scenario == "nologin":
    print("Error: authentication required", file=sys.stderr)
    sys.exit(1)
if scenario == "silent":
    sys.exit(0)
emit(
    {
        "event": "init",
        "cwd": os.getcwd(),
        "tools": [],
        "permission_mode": "request-review",
        "model": "gemini-3-pro",
    }
)
emit(
    {
        "event": "step_update",
        "conversation_id": "conv-1",
        "step_index": 0,
        "state": "DONE",
        "step_type": "tool",
        "tool_name": "read_file",
    }
)
if scenario == "write":
    Path("new.txt").write_text("agent wrote this", encoding="utf-8")
if scenario == "denied":
    print("Tool write_file denied by permission rule write_file(*)", file=sys.stderr)
usage = {
    "input_tokens": 50,
    "output_tokens": 10,
    "thinking_tokens": 4,
    "cache_read_tokens": 5,
    "total_tokens": 69,
}
status = {"error": "ERROR", "waiting": "WAITING"}.get(scenario, "SUCCESS")
result = {
    "event": "result",
    "conversation_id": "conv-1",
    "status": status,
    "response": f"plan for: {prompt[:40]}" if status == "SUCCESS" else "",
    "duration_seconds": 1.0,
    "num_turns": 1,
    "usage": usage,
}
if status == "ERROR":
    result["error"] = "boom"
emit(result)
sys.exit(1 if status == "ERROR" else 0)
