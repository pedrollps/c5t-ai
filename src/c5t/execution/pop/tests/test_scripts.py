"""Tests for the Pop scripts: refusals, locks, and a full hook install driven through a pty."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import select
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pty = pytest.importorskip("pty", reason="Pop integration requires a Unix terminal")

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LIB = SCRIPTS / "lib-pop.sh"


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "C5T_"))}
    env.update(HOME=str(tmp_path / "home"), **extra)
    for name in ("CLAUDECODE", "CODEX_SANDBOX", "COPILOT_AGENT_SESSION_ID", "GEMINI_CLI"):
        env.pop(name, None)
    return env


def _sh(snippet: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-c", f'. "{LIB}"; {snippet}'],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_refuse_shared_paths(tmp_path: Path) -> None:
    env = _env(tmp_path)
    bad = _sh("refuse_shared /mnt/c/Users/dev/repo", env)
    assert bad.returncode == 2 and "under /mnt/c" in bad.stderr
    assert _sh(f"refuse_shared {tmp_path}/new/folder", env).returncode == 0


def test_refuse_agent_and_no_terminal(tmp_path: Path) -> None:
    agent = _sh("refuse_agent", _env(tmp_path, C5T_WORKER="1"))
    assert agent.returncode == 2 and "C5T_WORKER is set" in agent.stderr
    no_tty = _sh("refuse_agent", _env(tmp_path))
    assert no_tty.returncode == 2 and "in a terminal" in no_tty.stderr


def test_lock_file_writes_a_read_only_hash(tmp_path: Path) -> None:
    env = _env(tmp_path)
    target = tmp_path / "f.bin"
    target.write_bytes(b"abc")
    for _ in range(2):  # a second lock replaces the first
        assert _sh(f'lock_file "{target}" f', env).returncode == 0
    lock = tmp_path / "home/.local/share/c5t/locks/f.sha256"
    assert lock.read_text("utf-8").split()[0] == hashlib.sha256(b"abc").hexdigest()
    assert lock.stat().st_mode & 0o222 == 0


def test_install_refuses_without_a_terminal(tmp_path: Path) -> None:
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "x.whl").write_bytes(b"")
    done = subprocess.run(
        ["sh", str(SCRIPTS / "install-hook-pop.sh"), str(tmp_path / "w")],
        env=_env(tmp_path), capture_output=True, stdin=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace",
    )  # fmt: skip
    assert done.returncode == 2 and "in a terminal" in done.stderr
    assert not (tmp_path / "home/.local/share/c5t/venv").exists()


def test_launcher_refuses_a_folder_that_is_not_a_worktree(tmp_path: Path) -> None:
    done = subprocess.run(
        ["sh", str(SCRIPTS / "c5t-launch-pop.sh"), str(tmp_path), "--", "true"],
        env=_env(tmp_path), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )  # fmt: skip
    assert done.returncode == 2 and "not a git worktree" in done.stderr


def _record(path: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{path},sha256={digest},{len(data)}"


def fake_wheel(folder: Path) -> Path:
    """A tiny wheel with a c5t-hook-shim console script, so the install needs no index."""
    files = {
        "fakeshim.py": b"def main():\n    print('shim ok')\n",
        "fakeshim-0.1.dist-info/METADATA": b"Metadata-Version: 2.1\nName: fakeshim\nVersion: 0.1\n",
        "fakeshim-0.1.dist-info/WHEEL": b"Wheel-Version: 1.0\nGenerator: c5t\n"
        b"Root-Is-Purelib: true\nTag: py3-none-any\n",
        "fakeshim-0.1.dist-info/entry_points.txt": b"[console_scripts]\n"
        b"c5t-hook-shim = fakeshim:main\n",
    }
    record = [_record(name, data) for name, data in files.items()]
    record.append("fakeshim-0.1.dist-info/RECORD,,")
    files["fakeshim-0.1.dist-info/RECORD"] = ("\n".join(record) + "\n").encode()
    wheel = folder / "fakeshim-0.1-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return wheel


def drive(argv: list[str], env: dict[str, str], timeout: float = 120) -> tuple[int, str]:
    """Run argv on a pty, type back the challenge word, return (exit code, all output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(argv[0], argv, env)
    out, answered = b"", False
    while True:
        ready, _, _ = select.select([fd], [], [], timeout)
        if not ready:
            os.kill(pid, 9)
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        word = re.search(rb"Type (c5t-\d+) to go on", out)
        if word and not answered:
            os.write(fd, word.group(1) + b"\n")
            answered = True
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace")


@pytest.mark.skipif(sys.platform != "linux", reason="Pop scripts")
def test_full_install_through_a_pty(tmp_path: Path) -> None:
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    fake_wheel(wheels)
    env = _env(tmp_path)
    code, out = drive(["sh", str(SCRIPTS / "install-hook-pop.sh"), str(wheels), "fakeshim"], env)
    assert code == 0, out
    data = tmp_path / "home/.local/share/c5t"
    shim = data / "bin/c5t-hook-shim"
    assert shim.stat().st_mode & 0o777 == 0o555
    assert (
        subprocess.run(
            [str(shim)], capture_output=True, text=True, encoding="utf-8", errors="replace"
        ).stdout
        == "shim ok\n"
    )
    locks = sorted(p.name for p in (data / "locks").iterdir())
    assert locks == ["c5t-hook-shim.sha256", "wheel-fakeshim-0.1-py3-none-any.whl.sha256"]
    wrong, out = drive(["sh", "-c", f'. "{LIB}"; echo nope | challenge'], env)
    assert wrong != 0
