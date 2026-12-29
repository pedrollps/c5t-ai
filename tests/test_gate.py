"""Test gate, including command timeout is eight minutes."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _pids import wait_dead

from c5t.core.process import run_tool, start_tool
from c5t.verification.loop import gate


def write_config(tmp_path: Path, required: str = "ruff") -> Path:
    config = tmp_path / "HARNESS_GATES.yaml"
    config.write_text(
        f"""version: 1
profiles:
  test:
    root: pkg
    mode: absolute
    tests: false
    thresholds:
      cyclomatic: {{warn: 10, block: 15}}
      cognitive: {{warn: 15, block: 25}}
      params: {{warn: 5, block: 7}}
      crap: {{warn: 12, block: 20}}
    tools:
      required: [{required}]
      optional: []
    advisory: [total_coverage]
""",
        encoding="utf-8",
    )
    return config


def test_command_timeout_is_eight_minutes() -> None:
    assert gate.COMMAND_TIMEOUT_S == 480


def test_load_profile(tmp_path: Path) -> None:
    profile = gate.load_profile("test", write_config(tmp_path))
    assert profile.root == "pkg"
    assert profile.required_tools == ("ruff",)
    assert profile.thresholds["cyclomatic"].block == 15
    assert profile.advisory == frozenset({"total_coverage"})


def test_load_profile_rejects_missing_profile(tmp_path: Path) -> None:
    with pytest.raises(gate.GateError):
        gate.load_profile("nope", write_config(tmp_path))


def test_threshold_status() -> None:
    threshold = gate.Threshold(warn=10, block=15)
    assert gate.threshold_status(5, threshold) == "pass"
    assert gate.threshold_status(12, threshold) == "warn"
    assert gate.threshold_status(16, threshold) == "fail"


def test_coverage_status() -> None:
    threshold = gate.Threshold(warn=80, block=50)
    assert gate.coverage_status(95, threshold) == "pass"
    assert gate.coverage_status(70, threshold) == "warn"
    assert gate.coverage_status(40, threshold) == "fail"


def test_crap_value() -> None:
    assert gate.crap_value(10, 1.0) == pytest.approx(10.0)
    assert gate.crap_value(10, 0.0) == pytest.approx(110.0)


def test_coverage_fraction() -> None:
    data = {"files": {"pkg/a.py": {"executed_lines": [1, 2], "missing_lines": [3, 4]}}}
    assert gate.coverage_fraction(data, "pkg/a.py", 1, 4) == pytest.approx(0.5)
    assert gate.coverage_fraction(data, "pkg/a.py", 10, 12) == pytest.approx(1.0)


def test_parse_lizard_csv() -> None:
    output = (
        '10,8,100,2,11,"f@10-20@pkg/a.py","pkg/a.py","f","f( a )",10,20\n'
        '5,3,40,1,6,"g@1-6@pkg/a.py","pkg/a.py","g","g()",1,6\n'
    )
    functions = gate.parse_lizard_csv(output)
    assert len(functions) == 2
    assert functions[0].name == "f"
    assert functions[0].ccn == 8
    assert functions[0].params == 2


def test_planted_cyclomatic_blocks(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    body = "\n".join(f"    if x == {index}: return {index}" for index in range(20))
    (package / "bad.py").write_text(f"def ugly(x):\n{body}\n    return 0\n", encoding="utf-8")
    config = write_config(tmp_path)
    profile = gate.load_profile("test", config)
    check, functions = gate.lizard_metrics(profile, tmp_path)
    assert check.status == "pass"
    result = gate.metric_check("cyclomatic", functions, "ccn", profile.thresholds["cyclomatic"])
    assert result.status == "fail"
    assert isinstance(result.value, float)
    assert result.value > 15


def test_planted_blind_except_blocks(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text(
        "def ignore():\n    try:\n        return 1 / 0\n    except Exception:\n        pass\n",
        encoding="utf-8",
    )
    check = gate.command_check(
        "blind_except",
        ["ruff", "check", "--select", "BLE001,S110,S112", "bad.py"],
        tmp_path,
    )
    assert check.status == "fail"


def test_missing_required_tool_blocks(tmp_path: Path) -> None:
    config = write_config(tmp_path, required="tool-that-does-not-exist")
    report = gate.run_gate("test", repo=tmp_path, config_path=config, run_tests=False)
    assert report.blocked
    assert report.checks[0].name == "toolchain"
    assert report.checks[0].status == "error"


def test_report_markdown() -> None:
    report = gate.GateReport(
        profile="test",
        generated_at="2026-11-25T00:00:00+00:00",
        checks=(
            gate.Check("cyclomatic", "fail", value=20, limit="block 15", details="a.py:1 f=20"),
            gate.Check("types", "pass", value="exit 0"),
        ),
        blocked=True,
    )
    text = report.to_markdown()
    assert "**BLOCKED**" in text
    assert "## Code health" in text
    assert "## Physical validity" in text
    assert "cyclomatic" in text


def test_write_reports(tmp_path: Path) -> None:
    report = gate.GateReport("test", "now", (gate.Check("types", "pass"),), False)
    json_path = tmp_path / "reports" / "gate.json"
    md_path = tmp_path / "reports" / "gate.md"
    gate.write_report(report, json_path, md_path)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["blocked"] is False
    assert md_path.read_text(encoding="utf-8").startswith("# C5T gate")


def test_models_from_row() -> None:
    from c5t.verification.loop import models

    plan = models.Plan.from_row(
        {
            "plan_id": "P-1",
            "project": "c5t",
            "status": "draft",
            "spec_path": "PLAN/P-1.md",
            "created_at": "now",
        }
    )
    run = models.Run.from_row(
        {
            "run_id": "r-1",
            "ts_start": "now",
            "project": "c5t",
            "mode": "code",
            "harness": "omp",
            "model": "deepseek",
            "status": "running",
            "host": "test",
        }
    )
    event = models.Event.from_row(
        {"event_id": 1, "run_id": "r-1", "ts": "now", "kind": "x", "actor": "omp"}
    )
    grant = models.Grant.from_row(
        {
            "grant_id": "g-1",
            "ts": "now",
            "run_id": "r-1",
            "project": "c5t",
            "tier": "T2",
            "action_hash": "a" * 64,
            "nonce": "n-1",
            "ttl_s": 60,
        }
    )
    call = models.LLMCall.from_row(
        {
            "call_id": 1,
            "run_id": "r-1",
            "ts": "now",
            "provider": "local",
            "model": "x",
            "billing_mode": "local",
        }
    )
    result = models.GateResult.from_row(
        {
            "gate_id": 1,
            "run_id": "r-1",
            "ts": "now",
            "gate": "cc",
            "track": "code_health",
            "passed": 1,
        }
    )
    fallback = models.Fallback.from_row({"fb_id": "FB-1", "created_at": "now", "reason": "test"})
    assert plan.plan_id == "P-1"
    assert run.run_id == "r-1"
    assert event.event_id == 1
    assert grant.nonce == "n-1"
    assert call.call_id == 1
    assert result.passed == 1
    assert fallback.fb_id == "FB-1"


def test_complexipy_metrics(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "a.py").write_text(
        "def f(x):\n    if x:\n        return 1\n    return 0\n", encoding="utf-8"
    )
    profile = gate.load_profile("test", write_config(tmp_path))
    check = gate.complexipy_metrics(profile, tmp_path, tmp_path)
    assert check.status in {"pass", "warn"}


def test_coverage_run_with_tests(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src/c5t").mkdir(parents=True)
    (repo / "src/c5t" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src/c5t" / "a.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text(
        "from c5t.a import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    (repo / "pytest.ini").write_text("[pytest]\npythonpath = src\n", encoding="utf-8")
    profile = gate.Profile(
        "test",
        "src/c5t",
        "absolute",
        True,
        "main",
        {"total_coverage": gate.Threshold(warn=80)},
        ("coverage",),
        (),
        frozenset({"total_coverage"}),
    )
    work = tmp_path / "work"
    work.mkdir()
    check, data, xml = gate.coverage_run(profile, repo, work, True)
    assert check.status in {"pass", "warn"}
    assert data is not None
    assert xml is not None and xml.exists()


def test_crap_check_pass_and_fail() -> None:
    profile = gate.Profile(
        "test",
        "c5t",
        "absolute",
        False,
        "main",
        {"crap": gate.Threshold(warn=12, block=20)},
        (),
        (),
        frozenset(),
    )
    functions = (gate.FunctionMetric("a.py", "f", 1, 4, 4, 10, 2),)
    covered = {"files": {"a.py": {"executed_lines": [1, 2, 3, 4], "missing_lines": []}}}
    missing = {"files": {"a.py": {"executed_lines": [], "missing_lines": [1, 2, 3, 4]}}}
    assert gate.crap_check(profile, functions, covered).status == "pass"
    assert gate.crap_check(profile, functions, missing).status == "fail"
    assert gate.crap_check(profile, functions, None).status == "skip"


def test_diff_coverage_check(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    profile = gate.Profile(
        "test",
        "c5t",
        "absolute",
        False,
        "main",
        {"diff_coverage": gate.Threshold(block=85)},
        (),
        (),
        frozenset(),
    )
    monkeypatch.setattr(gate, "resolve_tool", lambda name: "diff-cover")
    monkeypatch.setattr(gate, "run_command", lambda *args, **kwargs: (0, "ok"))
    check = gate.diff_coverage_check(profile, tmp_path, tmp_path, tmp_path / "cov.xml")
    assert check.status == "pass"
    monkeypatch.setattr(gate, "run_command", lambda *args, **kwargs: (1, "No lines to report"))
    assert (
        gate.diff_coverage_check(profile, tmp_path, tmp_path, tmp_path / "cov.xml").status == "skip"
    )
    monkeypatch.setattr(gate, "run_command", lambda *args, **kwargs: (1, "below threshold"))
    assert (
        gate.diff_coverage_check(profile, tmp_path, tmp_path, tmp_path / "cov.xml").status == "fail"
    )
    assert gate.diff_coverage_check(profile, tmp_path, tmp_path, None).status == "skip"


def test_optional_checks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    profile = gate.Profile(
        "test",
        "c5t",
        "absolute",
        False,
        "main",
        {},
        (),
        ("dead_code", "duplication"),
        frozenset(),
    )
    monkeypatch.setattr(
        gate,
        "command_check",
        lambda name, argv, cwd, advisory=False: gate.Check(name, "warn"),
    )
    checks = gate.optional_checks(profile, tmp_path)
    assert [check.name for check in checks] == ["dead_code", "duplication"]


def test_cli_gate(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from c5t.verification.loop import cli

    report = gate.GateReport("test", "now", (gate.Check("types", "pass"),), False)
    monkeypatch.setattr(gate, "run_gate", lambda **kwargs: report)
    assert cli.main(["gate", "--no-tests"]) == 0
    assert "gate: PASS" in capsys.readouterr().out


def test_cli_gate_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from c5t.verification.loop import cli

    def fail(**kwargs):
        raise gate.GateError("bad config")

    monkeypatch.setattr(gate, "run_gate", fail)
    assert cli.main(["gate"]) == 2
    assert "bad config" in capsys.readouterr().err


@pytest.mark.xdist_group("repo_root")
def test_run_gate_no_tests(gate_report_no_tests) -> None:
    report = gate_report_no_tests
    assert report.blocked is False
    assert any(check.name == "lint" for check in report.checks)


_TREE_SCRIPT = """
import json, os, subprocess, sys, time
from pathlib import Path

go_file = Path(sys.argv[1])
pids_file = Path(sys.argv[2])
deadline = time.monotonic() + 60.0
while not go_file.exists():
    if time.monotonic() >= deadline:
        sys.exit(2)
    time.sleep(0.02)

grandchild = subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)"])
tmp_file = pids_file.with_suffix(".tmp")
tmp_file.write_text(
    json.dumps({"child": os.getpid(), "grandchild": grandchild.pid}),
    encoding="utf-8",
)
os.replace(tmp_file, pids_file)
print("READY", flush=True)
time.sleep(60)
""".strip()


def test_run_command_timeout_kills_process_tree(tmp_path: Path) -> None:
    return_code, output = gate.run_command(
        [sys.executable, "-S", "-c", "import time; time.sleep(60)"],
        tmp_path,
        timeout_s=0.5,
    )
    assert return_code == 127
    assert "timeout after 0.5s; killed process tree via " in output
    if os.name == "nt":
        assert "killed process tree via job" in output


# run_command assigns the job right after Popen, so the child must not spawn before that.
# It waits until its innermost job is the fresh one (only the venv launcher and itself
# ever ran in it), not any job the test runner itself lives in (CI, terminals).
_WAIT_FOR_OWN_JOB = """
import ctypes, os, time
if os.name == "nt":
    info = (ctypes.c_uint32 * 12)()  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION; [9] = TotalProcesses
    query = ctypes.windll.kernel32.QueryInformationJobObject
    while not (query(None, 1, info, ctypes.sizeof(info), None) and info[9] <= 2):
        time.sleep(0.005)
"""


@pytest.mark.parametrize(("linger_s", "timeout_s"), [(0, 30), (60, 0.75)])
def test_run_command_leaves_no_grandchild(tmp_path: Path, linger_s: int, timeout_s: float) -> None:
    pid_file = tmp_path / "grandchild.pid"
    script = _WAIT_FOR_OWN_JOB + (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(60)'])\n"
        "pathlib.Path(sys.argv[1]).write_text(str(child.pid))\n"
        "time.sleep(int(sys.argv[2]))\n"
    )
    argv = [sys.executable, "-S", "-c", script, str(pid_file), str(linger_s)]
    return_code, output = gate.run_command(argv, tmp_path, timeout_s=timeout_s)
    if not pid_file.exists():
        # The grandchild is ready ~0.15 s after spawn (perf/floors/grandchild_ready.py);
        # a loaded machine that has not got there by the deadline gets one roomy retry.
        return_code, output = gate.run_command(argv, tmp_path, timeout_s=max(timeout_s, 10))
    assert return_code == (127 if linger_s else 0), output
    assert pid_file.exists(), "grandchild never started"
    pid = int(pid_file.read_text())
    assert wait_dead(pid)


def test_resolve_tool_falls_back_to_interpreter_scripts_dir() -> None:
    original = os.environ["PATH"]
    os.environ["PATH"] = ""
    try:
        found = gate.resolve_tool("ruff")
    finally:
        os.environ["PATH"] = original
    assert found is not None
    assert Path(found).parent == Path(sys.executable).parent


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_kills_child_and_grandchild(tmp_path: Path) -> None:
    script = tmp_path / "spawn_grandchild_for_job.py"
    go_file = tmp_path / "go.flag"
    pids_file = tmp_path / "pids.json"
    script.write_text(_TREE_SCRIPT, encoding="utf-8")
    process = start_tool(
        [sys.executable, "-S", str(script), str(go_file), str(pids_file)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    job = gate._WindowsJob(process)  # pyright: ignore[reportPrivateUsage]
    try:
        go_file.write_text("1", encoding="utf-8")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if pids_file.exists():
                break
            if process.poll() is not None:
                pytest.fail(f"child exited prematurely with rc={process.returncode}")
            time.sleep(0.02)
        else:
            pytest.fail("grandchild did not write its pid")
        data = json.loads(pids_file.read_text(encoding="utf-8"))
        grandchild_pid = int(data["grandchild"])
        job.terminate()
        process.wait(timeout=5)
    finally:
        if process.poll() is None:
            process.kill()
        job.close()
    assert job.handle is None
    job.close()
    assert process.returncode is not None
    listed = run_tool(
        ["tasklist", "/FI", f"PID eq {grandchild_pid}", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert str(grandchild_pid) not in listed.stdout


class _FakeKernel:
    def __init__(
        self,
        create: int = 1234,
        set_info: int = 1,
        assign: int = 1,
        is_process: int = 1,
        in_job: int = 1,
        query: int = 1,
        active_processes: int = 0,
    ) -> None:
        self.create = create
        self.set_info = set_info
        self.assign = assign
        self.is_process = is_process
        self.in_job = in_job
        self.query = query
        self.active_processes = active_processes
        self.terminate_result = 1
        self.closed: list[int] = []

    def CreateJobObjectW(self, *_args: object) -> int:
        return self.create

    def SetInformationJobObject(self, *_args: object) -> int:
        return self.set_info

    def AssignProcessToJobObject(self, *_args: object) -> int:
        return self.assign

    def IsProcessInJob(self, *args: object) -> int:
        result = ctypes.cast(args[2], ctypes.POINTER(ctypes.c_int))
        result[0] = self.in_job
        return self.is_process

    def TerminateJobObject(self, *_args: object) -> int:
        return self.terminate_result

    def QueryInformationJobObject(self, *args: object) -> int:
        if self.query:
            acct = ctypes.cast(
                args[2],
                ctypes.POINTER(gate._JobBasicAccountingInfo),  # pyright: ignore[reportPrivateUsage]
            )
            acct.contents.ActiveProcesses = self.active_processes
        return self.query

    def CloseHandle(self, handle: int) -> int:
        self.closed.append(handle)
        return 1


class _FakeProcess:
    _handle = 5678


def _job_with_kernel(kernel: _FakeKernel) -> type[gate._WindowsJob]:
    class _Job(gate._WindowsJob):
        @classmethod
        def _load_kernel32(cls) -> object:
            return kernel

    return _Job


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_create_failure_raises() -> None:
    job_type = _job_with_kernel(_FakeKernel(create=0))
    with pytest.raises(OSError, match="CreateJobObjectW failed"):
        job_type(_FakeProcess())  # type: ignore[arg-type]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_set_failure_closes_handle() -> None:
    kernel = _FakeKernel(set_info=0)
    job_type = _job_with_kernel(kernel)
    with pytest.raises(OSError, match="SetInformationJobObject failed"):
        job_type(_FakeProcess())  # type: ignore[arg-type]
    assert kernel.closed == [1234]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_assign_failure_closes_handle() -> None:
    kernel = _FakeKernel(assign=0)
    job_type = _job_with_kernel(kernel)
    with pytest.raises(OSError, match="AssignProcessToJobObject failed"):
        job_type(_FakeProcess())  # type: ignore[arg-type]
    assert kernel.closed == [1234]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_missing_handles_raise() -> None:
    job = object.__new__(gate._WindowsJob)
    job.kernel32 = _FakeKernel()
    job.handle = None
    with pytest.raises(OSError, match="job handle unavailable"):
        job._configure_and_assign(_FakeProcess())  # pyright: ignore[reportPrivateUsage]
    job.handle = 1234

    class _NoHandle:
        pass

    with pytest.raises(OSError, match="process handle unavailable"):
        job._configure_and_assign(_NoHandle())  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_isprocess_failure_raises() -> None:
    job_type = _job_with_kernel(_FakeKernel(is_process=0))
    with pytest.raises(OSError, match="IsProcessInJob failed"):
        job_type(_FakeProcess())  # type: ignore[arg-type]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_not_assigned_raises() -> None:
    job_type = _job_with_kernel(_FakeKernel(in_job=0))
    with pytest.raises(OSError, match="not assigned"):
        job_type(_FakeProcess())  # type: ignore[arg-type]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_wait_rejects_closed_handle() -> None:
    job = object.__new__(gate._WindowsJob)
    job.kernel32 = _FakeKernel()
    job.handle = None
    with pytest.raises(OSError, match="already closed"):
        job._wait_until_empty(0.1)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_wait_query_failure_raises() -> None:
    job = object.__new__(gate._WindowsJob)
    job.kernel32 = _FakeKernel(query=0)
    job.handle = 1234
    with pytest.raises(OSError, match="QueryInformationJobObject failed"):
        job._wait_until_empty(0.1)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_wait_timeout_raises() -> None:
    job = object.__new__(gate._WindowsJob)
    job.kernel32 = _FakeKernel(active_processes=1)
    job.handle = 1234
    with pytest.raises(OSError, match="still has 1 active"):
        job._wait_until_empty(0.01)  # pyright: ignore[reportPrivateUsage]


def test_safe_kill_swallows_oserror() -> None:
    class _KillFails:
        def kill(self) -> None:
            raise OSError("already gone")

    gate._safe_kill(_KillFails())  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]


def test_reap_process_returns_when_already_exited() -> None:
    class _Exited:
        def poll(self) -> int:
            return 0

        def wait(self, timeout: float) -> int:
            raise AssertionError("wait should not run")

    gate._reap_process(_Exited())  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]


def test_reap_process_kills_after_two_timeouts() -> None:
    class _Hanging:
        def __init__(self) -> None:
            self.killed = False
            self.waits = 0

        def poll(self) -> None:
            return None

        def wait(self, timeout: float) -> int:
            self.waits += 1
            raise subprocess.TimeoutExpired("cmd", timeout)

        def kill(self) -> None:
            self.killed = True

    process = _Hanging()
    gate._reap_process(process)  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]
    assert process.killed
    assert process.waits == 2


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_terminate_closed_raises() -> None:
    job = object.__new__(gate._WindowsJob)
    job.kernel32 = _FakeKernel()
    job.handle = None
    with pytest.raises(OSError, match="already closed"):
        job.terminate()


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_windows_job_terminate_failure_raises_and_closes() -> None:
    kernel = _FakeKernel()
    kernel.terminate_result = 0
    job = object.__new__(gate._WindowsJob)
    job.kernel32 = kernel
    job.handle = 1234
    with pytest.raises(OSError, match="TerminateJobObject failed"):
        job.terminate()
    assert kernel.closed == [1234]
