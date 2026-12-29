"""Real Pi, real c5t extension and shim, fake model: runs only when C5T_PI_BIN names a pi binary.

Pi talks to tests/fakes/fake_openai.py on loopback with a temporary agent folder, so nothing
of the real Pi setup (sign-in, settings) is read or changed.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from c5t.execution.harness.pi import hooks as pi_hooks

PI = os.environ.get("C5T_PI_BIN")
FAKES = Path(__file__).parent / "fakes"
SRC = Path(__file__).parents[4]
pytestmark = pytest.mark.skipif(not PI, reason="set C5T_PI_BIN to a pi binary to run")


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _setup(root: Path, port: int, shim: list[str]) -> dict[str, str]:
    agent, work, home = root / "agent", root / "work", root / "home"
    for folder in (agent / "extensions", work / "src", home):
        folder.mkdir(parents=True, exist_ok=True)
    provider = {
        "baseUrl": f"http://127.0.0.1:{port}/v1",
        "api": "openai-completions",
        "apiKey": "x",
        "models": [{"id": "fake-1", "contextWindow": 32000, "maxTokens": 1000}],
    }
    (agent / "models.json").write_text(json.dumps({"providers": {"fake": provider}}))
    hook = [sys.executable, "-c", HOOK, str(root / "hook-calls.jsonl")]
    argv = [*shim, "--harness", "pi", "--log", str(root / "shim.log"), "--", *hook]
    text = pi_hooks.template().replace(
        pi_hooks.PLACEHOLDER, f"/* C5T_SHIM_ARGV */ {json.dumps(argv)} /* END */"
    )
    (agent / "extensions" / pi_hooks.FILE_NAME).write_text(text)
    return {
        **os.environ,
        "HOME": str(home),
        "PI_CODING_AGENT_DIR": str(agent),
        "PYTHONPATH": str(SRC),
        "C5T_WORKER": "1",
    }


HOOK = "import json,sys; open(sys.argv[1],'a').write(json.dumps(json.load(sys.stdin))+'\\n')"
SHIM = [sys.executable, "-m", "c5t.execution.harness.hook_shim"]


def _run(tmp_path: Path, tool: dict, shim: list[str] = SHIM) -> Path:
    port = _port()
    env = _setup(tmp_path, port, shim)
    log = tmp_path / "server.log"
    server = subprocess.Popen(
        [sys.executable, str(FAKES / "fake_openai.py"), str(port), json.dumps(tool), str(log)]
    )
    try:
        time.sleep(0.8)
        argv = [PI, "--print", "--no-session", "--provider", "fake", "--model", "fake-1"]
        subprocess.run(
            [*argv, "--", "do the task"],
            cwd=tmp_path / "work",
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
            check=True,
        )
    finally:
        server.kill()
    return log


def _tool_reply(log: Path) -> str:
    replies = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    return next(str(r["content"]) for r in replies if r.get("role") == "tool")


def test_allowed_write_runs_and_the_hook_sees_it(tmp_path):
    _run(tmp_path, {"name": "write", "args": {"path": "src/a.py", "content": "x = 2\n"}})
    assert (tmp_path / "work" / "src" / "a.py").read_text("utf-8") == "x = 2\n"
    call = json.loads((tmp_path / "hook-calls.jsonl").read_text("utf-8"))
    assert call["harness"] == "pi" and call["paths"] == ["src/a.py"] and call["session_id"]


def test_protected_write_is_blocked_before_the_hook(tmp_path):
    log = _run(tmp_path, {"name": "write", "args": {"path": ".pi/extensions/x.ts", "content": ""}})
    assert not (tmp_path / "work" / ".pi").exists()
    assert not (tmp_path / "hook-calls.jsonl").exists()
    assert "c5t scope hook" in _tool_reply(log)


def test_missing_shim_blocks_the_call(tmp_path):
    log = _run(
        tmp_path, {"name": "bash", "args": {"command": "touch pwned"}}, [str(tmp_path / "x")]
    )
    assert not (tmp_path / "work" / "pwned").exists()
    assert "shim did not run" in _tool_reply(log)
