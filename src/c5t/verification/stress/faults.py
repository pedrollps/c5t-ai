"""Breaks the plumbing on purpose for a case: fake tools, hidden modules, no network, bad files."""

from __future__ import annotations

import hashlib
import os
import random
import shutil
import stat
import sys
from pathlib import Path

DEAD_PROXY = "http://127.0.0.1:9"

_SHIM_BODY = {
    "shim_hang": "import time\ntime.sleep(3600)\n",
    "shim_crash": "import os\nos._exit(139)\n",
    "shim_truncated": 'print(\'{"status": "PA\', end="", flush=True)\n',
    "shim_garbage": "print('not json \\x00\\x7f at all')\n",
}


def _write_shim(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / name
    script.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8", newline="\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if os.name == "nt":
        (folder / f"{name}.cmd").write_text(
            f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8", newline="\n"
        )


def _prepend(env: dict[str, str], key: str, value: str) -> None:
    old = env.get(key, "")
    env[key] = value + (os.pathsep + old if old else "")


def corrupt_copy(src: Path, dest_dir: Path, seed: str) -> Path:
    """Copy src and flip a few bytes, the same bytes for the same seed."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    data = bytearray(src.read_bytes())
    rng = random.Random(hashlib.sha256(seed.encode()).hexdigest())  # noqa: S311 (not crypto)
    for _ in range(max(1, len(data) // 64)):
        if not data:
            break
        i = rng.randrange(len(data))
        data[i] ^= 0xFF
    dest.write_bytes(bytes(data))
    return dest


def apply(
    fault: str, target: str, cmd: list[str], env: dict[str, str], tmp: Path, seed: str
) -> tuple[list[str], dict[str, str]]:
    """Return the command and environment with the fault in place."""
    env = dict(env)
    if fault == "none":
        return cmd, env
    if fault in _SHIM_BODY:
        _write_shim(tmp / "shim", target, _SHIM_BODY[fault])
        _prepend(env, "PATH", str(tmp / "shim"))
        return cmd, env
    if fault == "hide_module":
        hide = tmp / "hide"
        hide.mkdir(parents=True, exist_ok=True)
        (hide / f"{target}.py").write_text(
            "raise ImportError('hidden by c5t stress')\n", encoding="utf-8", newline="\n"
        )
        _prepend(env, "PYTHONPATH", str(hide))
        return cmd, env
    if fault == "no_network":
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
            env[key] = DEAD_PROXY
        env["NO_PROXY"] = env["no_proxy"] = ""
        return cmd, env
    if fault == "corrupt_file":
        bad = corrupt_copy(Path(target), tmp / "corrupt", seed)
        return [str(bad) if part == target else part for part in cmd], env
    raise ValueError(f"unknown fault: {fault}")


def cleanup(tmp: Path) -> None:
    """Remove the case's scratch folder."""
    shutil.rmtree(tmp, ignore_errors=True)
