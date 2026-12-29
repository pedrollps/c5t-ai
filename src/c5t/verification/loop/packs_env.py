"""B6: the packs venv lives outside every worktree, pinned by the packs ``uv.lock`` sha256.

Layout: ``<data_dir>/packs-env/<lock sha256[:16]>/`` holding ``venv/``, a copy of ``uv.lock``
and ``MANIFEST.sha256`` (``lock <sha256>`` then ``<sha256>  <relative path>`` per entry).
tools/install_packs_env.py (human-only) is the only writer. A Base B criteria argv names the
env as ``{packs_python:<full uv.lock sha256>}``; :func:`resolve` turns it into the venv python
only when the pinned lock, the stored lock and every file on disk match the manifest.
Read-only: nothing here writes.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Final

from c5t.verification.loop import paths

MANIFEST: Final[str] = "MANIFEST.sha256"
LOCK: Final[str] = "uv.lock"
TOKEN: Final[re.Pattern[str]] = re.compile(r"\{packs_python:([0-9a-f]{64})\}")
MISSING: Final[str] = "missing_tool"  # an optional criterion may be SKIPPED for this one
MISMATCH: Final[str] = "packs_env_mismatch"  # tampered or wrong lock: never SKIPPED


class PacksEnvError(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def env_dir(lock_sha: str) -> Path:
    return paths.data_dir() / "packs-env" / lock_sha[:16]


def venv_python(home: Path) -> Path:
    return home / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def tree(home: Path) -> dict[str, str]:
    """Every entry under ``home`` but the manifest; links hash as their target, never followed."""
    found: dict[str, str] = {}
    for root, dirs, files in os.walk(home):
        base = Path(root)
        links = [name for name in dirs if _is_link(base / name)]
        dirs[:] = [name for name in dirs if name not in links]
        for name in links + files:
            path = base / name
            rel = path.relative_to(home).as_posix()
            if rel == MANIFEST:
                continue
            if _is_link(path):
                data = b"link:" + os.readlink(path).encode("utf-8")
                found[rel] = hashlib.sha256(data).hexdigest()
            else:
                found[rel] = sha256_file(path)
    return found


def manifest(home: Path, lock_sha: str) -> bytes:
    lines = [f"lock {lock_sha}"]
    lines += [f"{digest}  {rel}" for rel, digest in sorted(tree(home).items())]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _parse(text: str) -> tuple[str, dict[str, str]]:
    lines = text.splitlines()
    if not lines or not lines[0].startswith("lock ") or len(lines[0]) != 69:
        raise PacksEnvError(MISMATCH, "manifest without lock header")
    entries: dict[str, str] = {}
    for line in lines[1:]:
        digest, sep, rel = line.partition("  ")
        if not sep or len(digest) != 64 or not rel or rel in entries:
            raise PacksEnvError(MISMATCH, f"malformed manifest line: {line!r}")
        entries[rel] = digest
    return lines[0][5:], entries


def verify(home: Path, lock_sha: str) -> Path:
    """Return the venv python of ``home``, or raise PacksEnvError (missing or mismatch)."""
    python = venv_python(home)
    if not (home / MANIFEST).is_file() or not python.is_file():
        raise PacksEnvError(MISSING, f"packs env not installed: {home}")
    pinned, entries = _parse((home / MANIFEST).read_text(encoding="utf-8"))
    if pinned != lock_sha:
        raise PacksEnvError(MISMATCH, f"manifest lock {pinned} differs from pin {lock_sha}")
    if not (home / LOCK).is_file() or sha256_file(home / LOCK) != lock_sha:
        raise PacksEnvError(MISMATCH, "stored uv.lock differs from the pinned hash")
    actual = tree(home)
    if actual != entries:
        changed = sorted(set(actual.items()) ^ set(entries.items()))[:5]
        raise PacksEnvError(MISMATCH, f"packs env differs from MANIFEST: {changed}")
    return python


def resolve(part: str) -> str | None:
    """``None`` when ``part`` is not a packs placeholder, else the verified python path."""
    if not part.startswith("{packs_python"):
        return None
    match = TOKEN.fullmatch(part)
    if match is None:
        raise PacksEnvError(MISMATCH, f"malformed packs placeholder: {part}")
    # shortcut: re-hashes the whole venv per call; cache per run if big packs make it slow.
    return str(verify(env_dir(match[1]), match[1]))
