"""Tests for running one case: expected verdicts, false PASS, faults and repeats."""

import sys

from c5t.verification.stress.faults import corrupt_copy
from c5t.verification.stress.run import run_case
from c5t.verification.stress.tests.conftest import case
from c5t.verification.stress.verdict import Status

PY = sys.executable

ECHO = """
import json, sys
print(json.dumps({"status": sys.argv[1], "reason": sys.argv[2] if len(sys.argv) > 2 else ""}))
"""

# A small judge: calls a tool by name and must never PASS on broken tool output.
JUDGE = """
import json, os, shutil, subprocess, sys
from pathlib import Path
from c5t.core.process import capture_tool
try:
    tool = shutil.which(sys.argv[1]) or sys.argv[1]
    cmd = [tool]
    if os.name == "nt" and tool.endswith(".cmd"):
        cmd = [sys.executable, str(Path(tool).with_suffix(""))]
    p = capture_tool(cmd, timeout=2)
    out = json.loads(p.stdout)
    status = out["status"] if p.returncode == 0 else "INDETERMINATE"
except FileNotFoundError:
    status = "SKIPPED"
except Exception:
    status = "INDETERMINATE"
print(json.dumps({"status": status, "reason": "judge"}))
"""

# A bad judge that trusts exit code 0: the stress run must catch it.
TRUSTING_JUDGE = """
import json, shutil, subprocess, sys
p = subprocess.run([shutil.which(sys.argv[1]) or sys.argv[1]], capture_output=True, text=True)
print(json.dumps({"status": "PASS" if p.returncode == 0 else "FAIL", "reason": "trusting"}))
"""


def test_known_bad_behaves(tool, tmp_path):
    t = tool("echo", ECHO)
    res = run_case(case([PY, t, "FAIL", "wrong sign"], reason_has="sign"), tmp_path)
    assert res.outcome is Status.PASS


def test_false_pass_is_flagged(tool, tmp_path):
    t = tool("echo", ECHO)
    res = run_case(case([PY, t, "PASS"]), tmp_path)
    assert res.outcome is Status.FAIL
    assert res.false_pass


def test_reason_must_match(tool, tmp_path):
    t = tool("echo", ECHO)
    res = run_case(case([PY, t, "FAIL", "other"], reason_has="sign"), tmp_path)
    assert res.outcome is Status.FAIL
    assert "reason lacks" in res.detail


def test_missing_need_skips(tool, tmp_path):
    res = run_case(case(["x"], needs=("env:C5T_STRESS_NEVER_SET",)), tmp_path)
    assert res.outcome is Status.SKIPPED


def test_no_verdict_and_hang_and_bad_exe_fail(tool, tmp_path):
    quiet = tool("quiet", "print('hello')\n")
    assert "no verdict" in run_case(case([PY, quiet]), tmp_path).detail
    hang = tool("hang", "import time\ntime.sleep(30)\n")
    assert "hung" in run_case(case([PY, hang], timeout_s=1), tmp_path).detail
    assert "could not start" in run_case(case([str(tmp_path / "nope")]), tmp_path).detail


def test_shims_make_judge_say_indeterminate(tool, tmp_path):
    judge = tool("judge", JUDGE)
    for fault in ("shim_hang", "shim_crash", "shim_truncated", "shim_garbage"):
        c = case(
            [PY, judge, "faketool"],
            expect=("INDETERMINATE", "SKIPPED"),
            stage="plumbing",
            fault=fault,
            fault_target="faketool",
            id=fault,
        )
        res = run_case(c, tmp_path)
        assert res.outcome is Status.PASS, (fault, res.detail)


def test_missing_tool_gives_skipped(tool, tmp_path):
    judge = tool("judge", JUDGE)
    c = case([PY, judge, "c5t-no-such-tool"], expect=("SKIPPED",), stage="plumbing")
    assert run_case(c, tmp_path).outcome is Status.PASS


def test_trusting_judge_is_caught(tool, tmp_path):
    judge = tool("judge", TRUSTING_JUDGE)
    c = case(
        [PY, judge, "faketool"],
        expect=("INDETERMINATE", "SKIPPED"),
        stage="plumbing",
        fault="shim_garbage",
        fault_target="faketool",
    )
    res = run_case(c, tmp_path)
    assert res.outcome is Status.FAIL
    assert res.false_pass


def test_hidden_module_gives_skipped(tool, tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "fancylib.py").write_text("X = 1\n")
    monkeypatch.setenv("PYTHONPATH", str(lib))
    t = tool(
        "uses",
        """
import json
try:
    import fancylib
    s = "PASS"
except ImportError:
    s = "SKIPPED"
print(json.dumps({"status": s, "reason": "tool_missing"}))
""",
    )
    c = case(
        [PY, t],
        expect=("SKIPPED",),
        stage="plumbing",
        fault="hide_module",
        fault_target="fancylib",
        reason_has="tool_missing",
    )
    assert run_case(c, tmp_path).outcome is Status.PASS


def test_no_network(tool, tmp_path):
    t = tool(
        "net",
        """
import json, urllib.request
try:
    urllib.request.urlopen("http://example.com/", timeout=3)
    s = "PASS"
except Exception:
    s = "INDETERMINATE"
print(json.dumps({"status": s}))
""",
    )
    c = case([PY, t], expect=("INDETERMINATE",), stage="plumbing", fault="no_network")
    assert run_case(c, tmp_path).outcome is Status.PASS


def test_corrupt_locked_file_fails(tool, tmp_path):
    data = tmp_path / "motor.log"
    data.write_bytes(b"0123456789" * 20)
    import hashlib

    lock = hashlib.sha256(data.read_bytes()).hexdigest()
    t = tool(
        "locked",
        f"""
import hashlib, json, sys
h = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
ok = h == "{lock}"
print(json.dumps({{"status": "PASS" if ok else "FAIL", "reason": "" if ok else "tampered"}}))
""",
    )
    c = case(
        [PY, t, data],
        expect=("FAIL",),
        fault="corrupt_file",
        fault_target=str(data),
        reason_has="tampered",
    )
    assert run_case(c, tmp_path).outcome is Status.PASS
    a = corrupt_copy(data, tmp_path / "a", "seed").read_bytes()
    b = corrupt_copy(data, tmp_path / "b", "seed").read_bytes()
    assert a == b != data.read_bytes()


def test_repeat_same_and_different(tool, tmp_path):
    steady = tool(
        "steady",
        """
import json, time
print(json.dumps({"status": "PASS", "value": 0.632, "timestamp": time.time()}))
""",
    )
    c = case([PY, steady], expect=("PASS",), stage="repeat", repeat=2)
    assert run_case(c, tmp_path).outcome is Status.PASS
    wobbly = tool(
        "wobbly",
        """
import json, random
print(json.dumps({"status": "PASS", "value": random.random()}))
""",
    )
    c = case([PY, wobbly], expect=("PASS",), stage="repeat", repeat=2)
    res = run_case(c, tmp_path)
    assert res.outcome is Status.FAIL
    assert "differ" in res.detail


def test_repeat_artifact_hash(tool, tmp_path):
    art = tmp_path / "anexo.tex"
    t = tool(
        "annex",
        f"""
import json, random
open(r"{art}", "w").write(str(random.random()))
print(json.dumps({{"status": "PASS"}}))
""",
    )
    c = case([PY, t], expect=("PASS",), stage="repeat", repeat=2, artifact=str(art))
    assert run_case(c, tmp_path).outcome is Status.FAIL
