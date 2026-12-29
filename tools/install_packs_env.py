"""Install the fixed C5T packs env. Human-only: the owner runs it, never an agent.

    python tools/install_packs_env.py <c5t-packs dir> [--base-python <absolute python>]

Hashes <packs>/uv.lock, then builds <data_dir>/packs-env/<lock sha256[:16]>/: a copy of
uv.lock, venv/ from `uv sync --frozen --no-editable` (packs copied in, never linked to the
packs worktree) and MANIFEST.sha256 (lock hash + sha256 of every file). Base B criteria
name it as {packs_python:<lock sha256>}; packs_env.py re-checks the hashes on use.
Relock = rerun after the lock changes; the new lock gets its own directory. Exit 2 on any
failure.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "src"), str(Path(__file__).resolve().parent)]  # this repo's c5t + B1

from install_hook_bin import refusal  # noqa: E402

from c5t.verification.loop import packs_env  # noqa: E402

Runner = Callable[..., subprocess.CompletedProcess[bytes]]


def _sync(home: Path, packs: Path, base_python: Path, run: Runner) -> None:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found on PATH")
    argv = [uv, "sync", "--frozen", "--all-packages", "--no-dev", "--no-editable"]
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(home / "venv")}
    run([*argv, "--python", str(base_python)], cwd=packs, env=env, check=True)


def _build(home: Path, packs: Path, base_python: Path, lock_sha: str, run: Runner) -> None:
    home.mkdir(parents=True)
    shutil.copyfile(packs / packs_env.LOCK, home / packs_env.LOCK)
    if packs_env.sha256_file(home / packs_env.LOCK) != lock_sha:
        raise RuntimeError("uv.lock changed while installing")
    _sync(home, packs, base_python, run)
    if packs_env.sha256_file(packs / packs_env.LOCK) != lock_sha:
        raise RuntimeError("uv.lock changed while installing")
    (home / packs_env.MANIFEST).write_bytes(packs_env.manifest(home, lock_sha))
    packs_env.verify(home, lock_sha)  # hash re-check of what was just written


def install(packs: Path, base_python: Path, run: Runner = subprocess.run) -> Path:
    """Build the env for the lock in ``packs``; a failed build leaves the old env in place."""
    if not packs.is_absolute() or not base_python.is_absolute():
        raise ValueError("packs dir and base python must be absolute paths")
    if base_python.resolve().is_relative_to(REPO):
        raise ValueError("base python must live outside the repository")
    lock_sha = packs_env.sha256_file(packs / packs_env.LOCK)
    home = packs_env.env_dir(lock_sha)
    if home.resolve().is_relative_to(packs.resolve()) or home.resolve().is_relative_to(REPO):
        raise ValueError(f"packs env must live outside the worktrees: {home}")
    old = home.parent / f".old-{uuid.uuid4().hex}"
    if home.exists():
        home.rename(old)
    try:
        _build(home, packs, base_python, lock_sha, run)
    except BaseException:
        shutil.rmtree(home, ignore_errors=True)
        if old.exists():
            old.rename(home)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return home


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("packs", type=Path)
    parser.add_argument(
        "--base-python", type=Path, default=Path(getattr(sys, "_base_executable", sys.executable))
    )
    args = parser.parse_args(argv)
    reason = refusal(os.environ, sys.stdin.isatty())
    if reason:
        print(f"REFUSED: {reason}", file=sys.stderr)
        return 2
    try:
        packs = args.packs.resolve()
        lock_sha = packs_env.sha256_file(packs / packs_env.LOCK)
        print(f"packs:  {packs}\nlock:   {lock_sha}\nenv:    {packs_env.env_dir(lock_sha)}")
        if (
            input("type the first 16 chars of the lock sha256 to confirm: ").strip()
            != lock_sha[:16]
        ):
            print("REFUSED: confirmation did not match", file=sys.stderr)
            return 2
        home = install(packs, args.base_python)
        manifest_sha = packs_env.sha256_file(home / packs_env.MANIFEST)
    except (  # every expected failure exits 2, like the B1 installer
        EOFError,
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
        packs_env.PacksEnvError,
    ) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2
    print(f"installed {home}\nMANIFEST sha256: {manifest_sha}")
    print(
        f'Base B argv: ["{{packs_python:{lock_sha}}}", '
        '"-m", "c5t.verification.packs.common.cli", ...]'
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
