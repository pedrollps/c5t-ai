"""Tests for the Job Object style limits and the runner: CPU and file caps, leftovers killed."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from c5t.execution.pop import limits as lim
from c5t.execution.pop import sandbox
from c5t.execution.pop.cli import main
from c5t.execution.pop.runner import Options, run

resource = pytest.importorskip("resource", reason="Linux rlimits are required")


def test_parse_size() -> None:
    assert lim.parse_size("8G") == 8 << 30
    assert lim.parse_size("512m") == 512 << 20
    assert lim.parse_size("64KB") == 64 << 10
    assert lim.parse_size("") == 0 and lim.parse_size("1000") == 1000


def test_scope_argv_caps_the_whole_tree() -> None:
    argv = lim.scope_argv(lim.Limits(memory_bytes=1 << 30, tasks=64), "c5t-run-x", ["copilot"])
    assert argv[:4] == ["systemd-run", "--user", "--scope", "--quiet"]
    assert "MemoryMax=1073741824" in argv and "MemorySwapMax=0" in argv
    assert "TasksMax=64" in argv and "--unit=c5t-run-x" in argv
    assert argv[-2:] == ["--", "copilot"]


def test_rlimit_pairs_and_systemd_probe() -> None:
    pairs = dict(lim.rlimit_pairs(lim.Limits(memory_bytes=10, cpu_seconds=5, file_bytes=7)))
    assert pairs[resource.RLIMIT_CORE] == 0 and pairs[resource.RLIMIT_CPU] == 5
    assert resource.RLIMIT_AS not in pairs  # only on request
    assert resource.RLIMIT_AS in dict(lim.rlimit_pairs(lim.Limits(10, address_space=True)))

    def fails(*_a, **_k):
        return subprocess.CompletedProcess([], 1)

    if shutil.which("systemd-run") and shutil.which("systemctl"):
        assert lim.systemd_ready(fails) is False


def _opts(tmp_path: Path, **kw) -> Options:
    return Options(worktree=tmp_path, use_systemd=False, **kw)


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_cpu_cap_stops_a_busy_loop(tmp_path: Path) -> None:
    opts = _opts(tmp_path, limits=lim.Limits(cpu_seconds=1), timeout_s=30)
    rec = run(_py("while True: pass"), opts, tmp_path / "o", tmp_path / "e")
    assert rec.limits_way == "rlimit" and not rec.timed_out and rec.not_capped == []
    assert rec.exit_code in (-9, -24)  # SIGXCPU at the soft limit, SIGKILL at the hard one
    assert rec.seconds < 20


def test_file_size_cap(tmp_path: Path) -> None:
    code = "open('big','wb').write(b'x'*200000)"
    rec = run(
        _py(code),
        _opts(tmp_path, limits=lim.Limits(file_bytes=4096)),
        tmp_path / "o",
        tmp_path / "e",
    )
    assert rec.exit_code != 0
    assert (tmp_path / "big").stat().st_size <= 4096


def test_timeout_and_leftover_children_are_killed(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    code = (
        "import subprocess,sys;"
        f"p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"open({str(pidfile)!r},'w').write(str(p.pid))"
    )
    rec = run(_py(code), _opts(tmp_path), tmp_path / "o", tmp_path / "e")
    assert rec.exit_code == 0
    pid = int(pidfile.read_text("utf-8"))
    time.sleep(0.2)
    assert not Path(f"/proc/{pid}").exists() or "Z" in Path(f"/proc/{pid}/stat").read_text("utf-8")
    slow = run(
        _py("import time; time.sleep(30)"),
        _opts(tmp_path, timeout_s=0.5),
        tmp_path / "o",
        tmp_path / "e",
    )
    assert slow.timed_out and slow.exit_code is None


def test_missing_program_is_an_error(tmp_path: Path) -> None:
    rec = run(["/no/such/tool"], _opts(tmp_path), tmp_path / "o", tmp_path / "e")
    assert rec.error.startswith("could not start")


def test_bwrap_argv_shape(tmp_path: Path) -> None:
    argv = sandbox.bwrap_argv(
        "bwrap", ["tool"], tmp_path, [tmp_path / "h"], [tmp_path / "s"], False
    )
    assert argv[:3] == ["bwrap", "--ro-bind", "/"]
    i = argv.index("--bind")
    assert argv[i : i + 3] == ["--bind", str(tmp_path), str(tmp_path)]
    assert argv[argv.index("--tmpfs", i) + 1] == str(tmp_path / "s")
    assert "--unshare-net" in argv and argv[-2:] == ["--", "tool"]


BWRAP = sandbox.bwrap_path()
needs_bwrap = pytest.mark.skipif(
    not (BWRAP and sandbox.bwrap_works(BWRAP)), reason="bubblewrap missing or blocked"
)


@needs_bwrap
def test_bwrap_run_writes_only_the_worktree(tmp_path: Path) -> None:
    work, outside = tmp_path / "work", tmp_path / "outside"
    work.mkdir()
    outside.mkdir()
    code = (
        "import pathlib;pathlib.Path('in.txt').write_text('ok');"
        f"pathlib.Path({str(outside / 'x.txt')!r}).write_text('no')"
    )
    rec = run(_py(code), _opts(work, use_bwrap=True), tmp_path / "o", tmp_path / "e")
    assert rec.sandbox == "bwrap" and rec.exit_code != 0
    assert (work / "in.txt").read_text("utf-8") == "ok"
    assert not (outside / "x.txt").exists()
    # Read-only outside the worktree; under /tmp the folder is not even there (fresh tmpfs).
    err = (tmp_path / "e").read_text("utf-8")
    assert "Read-only file system" in err or "No such file or directory" in err


def test_cli_where_check_and_run(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.delenv(name, raising=False)
    assert main(["where"]) == 0
    assert json.loads(capsys.readouterr().out)["places"]["bin"].endswith(".local/share/c5t/bin")
    assert main(["check-path", "/mnt/c/Users"]) == 2
    assert "under /mnt/c" in capsys.readouterr().out
    work = tmp_path / "w"
    work.mkdir()
    out, err = str(tmp_path / "o"), str(tmp_path / "e")
    code = main(["run", "--worktree", str(work), "--no-systemd", "--out", out, "--err", err,
                 "--", sys.executable, "-c", "print('hi')"])  # fmt: skip
    rec = json.loads(capsys.readouterr().out)
    assert code == 0 and rec["limits_way"] == "rlimit" and Path(out).read_text("utf-8") == "hi\n"
    assert main(["run", "--worktree", str(work)]) == 2
    assert os.environ["HOME"] == str(tmp_path)


@needs_bwrap
def test_bwrap_makes_the_home_read_only(tmp_path: Path) -> None:
    home = Path.home() / f".c5t-pop-test-{os.getpid()}"
    home.mkdir()
    try:
        code = f"import pathlib;pathlib.Path({str(home / 'x')!r}).write_text('no')"
        rec = run(_py(code), _opts(tmp_path, use_bwrap=True), tmp_path / "o", tmp_path / "e")
        assert rec.exit_code != 0 and not (home / "x").exists()
        assert "Read-only file system" in (tmp_path / "e").read_text("utf-8")
    finally:
        home.rmdir()


def test_address_space_cap_on_request(tmp_path: Path) -> None:
    limits = lim.Limits(memory_bytes=512 << 20, address_space=True)
    rec = run(
        _py("x = bytearray(2 << 30)"),
        _opts(tmp_path, limits=limits),
        tmp_path / "o",
        tmp_path / "e",
    )
    assert rec.exit_code != 0
    assert "MemoryError" in (tmp_path / "e").read_text("utf-8")


def test_rlimit_way_names_the_caps_it_cannot_set(tmp_path: Path) -> None:
    limits = lim.Limits(memory_bytes=1 << 30, tasks=32)
    rec = run(_py("pass"), _opts(tmp_path, limits=limits), tmp_path / "o", tmp_path / "e")
    assert rec.not_capped == ["tasks", "memory_bytes"]
    from c5t.execution.pop.runner import uncapped

    assert uncapped(limits, scope_ok=True) == []
