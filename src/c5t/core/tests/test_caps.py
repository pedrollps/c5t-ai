"""Caps stop planted runaways with the right reason, through the Rust launcher and without it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from c5t.core import caps

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows caps run on the PC")
PY = sys.executable
DIST = Path(__file__).resolve().parents[4] / "caps-rs" / "dist" / "c5t-cap-linux-x86_64"


@pytest.fixture(params=["launcher", "python"])
def way(request, monkeypatch) -> str:
    if request.param == "launcher":
        binary = caps.launcher() or (str(DIST) if DIST.is_file() else "")
        if not binary:
            pytest.skip("c5t-cap is not built here")
        monkeypatch.setenv(caps.BIN_ENV, binary)
    else:
        monkeypatch.setenv(caps.BIN_ENV, "")
        monkeypatch.setattr(caps, "launcher", lambda: None)
    return request.param


def _run(code: str, limit: caps.Caps) -> caps.Capped:
    return caps.run("test", [PY, "-c", code], caps=limit)


def test_a_normal_run_passes_through(way) -> None:
    done = _run(
        "import sys; print(sys.stdin.read().upper()); sys.exit(3)", caps.Caps(1 << 30, 10, 20)
    )
    assert done.returncode == 3 and done.cap == ""


def test_input_and_output(way) -> None:
    done = caps.run(
        "test",
        [PY, "-c", "import sys; print(sys.stdin.read()[::-1])"],
        stdin="abc",
        caps=caps.Caps(wall_s=20),
    )
    assert done.stdout.strip() == "cba" and done.cap == ""


def test_wall_cap_stops_the_whole_tree(way, tmp_path) -> None:
    marker = tmp_path / "child.pid"
    code = (
        "import subprocess, sys, time\n"
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(marker)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    done = _run(code, caps.Caps(wall_s=1.5))
    assert done.cap.startswith("time cap")
    child = int(marker.read_text())
    assert not Path(f"/proc/{child}").exists() or "Z" in Path(f"/proc/{child}/stat").read_text()


def test_cpu_cap(way) -> None:
    assert _run("while True: pass", caps.Caps(cpu_s=1, wall_s=30)).cap.startswith("CPU time cap")


def test_memory_cap(way) -> None:
    done = _run(
        "x = [bytes(10**6) for _ in range(4000)]", caps.Caps(memory_bytes=300 << 20, wall_s=30)
    )
    assert done.cap.startswith("memory cap") and done.returncode != 0


def test_a_crash_is_not_a_cap(way) -> None:
    done = _run("import os, signal; os.kill(os.getpid(), signal.SIGSEGV)", caps.Caps(wall_s=20))
    assert done.returncode != 0 and done.cap == ""


def test_config_changes_one_kind(tmp_path) -> None:
    path = tmp_path / "caps.toml"
    path.write_text('[omc]\nmemory = "6G"\ncpu_s = 900\n', "utf-8")
    got = caps.caps_for("omc", {caps.ENV: str(path)})
    assert (got.memory_bytes, got.cpu_s, got.wall_s) == (
        6 << 30,
        900.0,
        caps.DEFAULTS["omc"].wall_s,
    )
    assert caps.caps_for("llama-server", {}) == caps.Caps(7 << 30, 0, 0)  # memory only


def test_windows_without_the_launcher_refuses(monkeypatch) -> None:
    monkeypatch.setattr(caps, "launcher", lambda: None)
    monkeypatch.setattr(caps.sys, "platform", "win32")
    with pytest.raises(OSError, match="not installed"):
        caps.run("omc", ["omc"])
