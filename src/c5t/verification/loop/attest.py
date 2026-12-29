"""Signed D1 attestation: TTY confirmation + HMAC, never a self-declared field."""

from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from c5t.core.git import run_git

from . import paths, receipt_schema

__all__ = [
    "ATTESTATION_KEY_ENV",
    "AttestError",
    "attestation_path",
    "create_attestation",
    "is_used",
    "key_path",
    "load_key",
    "mark_used",
    "verify_record",
    "write_tree",
]

ATTESTATION_KEY_ENV = "C5T_ATTEST_KEY"
_PRIVATE = "private"
_KEY = "attest.key"


class AttestError(ValueError):
    """The attestation is missing, malformed, unsigned or covers a forbidden path."""


def key_path() -> Path:
    override = os.environ.get(ATTESTATION_KEY_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return (paths.data_dir() / _PRIVATE / _KEY).resolve()


def load_key(*, create: bool = False) -> bytes:
    path = key_path()
    if not path.exists():
        if not create:
            raise AttestError(f"attestation key missing: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        data = os.urandom(32)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    data = path.read_bytes()
    if len(data) < 32:
        raise AttestError("attestation key is too short")
    return data


def _canonical(record: dict[str, object]) -> bytes:
    body = {key: value for key, value in record.items() if key != "mac"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _sign(record: dict[str, object], key: bytes) -> str:
    return hmac.new(key, _canonical(record), hashlib.sha256).hexdigest()


def verify_record(record: object) -> bool:
    if receipt_schema.problems("attestation", record):
        return False
    values = cast(dict[str, object], record)
    try:
        key = load_key()
    except (AttestError, OSError):
        return False
    return hmac.compare_digest(str(values["mac"]), _sign(values, key))


def _used_marker(record: dict[str, object]) -> Path:
    """Single-use ledger in the private root, next to the key: one file per consumed MAC."""
    return key_path().parent / "used" / str(record.get("mac", ""))


def is_used(record: dict[str, object]) -> bool:
    """True once the record was consumed, even if the repo copy was restored to its pre-use
    bytes.
    """
    return bool(record.get("used_commit")) or _used_marker(record).is_file()


def _git_out(repo: Path, *args: str) -> str:
    return run_git([*args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def write_tree(repo: Path) -> str:
    """The tree of the index right now: what an attestation signs."""
    return _git_out(repo, "write-tree")


def attestation_path(repo: Path, intent_id: str) -> Path:
    return repo / ".c5t" / "attestations" / f"{intent_id}.json"


def forbidden_path(path: str) -> bool:
    path = os.path.normpath(path.replace("\\", "/")).replace("\\", "/").casefold()
    if path == ".." or path.startswith(("../", "/")) or os.path.isabs(path):
        return True
    prefixes = (
        "c5t/",
        "src/c5t/",
        "migrations/",
        "tests/",
        ".c5t/",
        ".claude/",
        ".opencode/",
        "scripts/",
    )
    names = {".pre-commit-config.yaml", "justfile", "pyproject.toml"}
    return (path + "/").startswith(prefixes) or path in names


@dataclass(frozen=True)
class AttestationRequest:
    intent_id: str
    base_commit: str
    allowed_paths: list[str]
    judge_cmd: str
    exit_code: int
    passed: int
    failed: int
    reason: str
    tree_sha: str = ""  # the tree the judge ran on; the index must still be exactly this


def _confirm(
    repo: Path, request: AttestationRequest, tree: str, input_fn: Callable[[str], str]
) -> None:
    """Human-only: real TTY on stdin and stdout, no agent marker, then the typed phrase."""
    from .merge import human_guard  # lazy: merge imports intent, which imports this module

    refusal = human_guard(sys.stdin, sys.stdout, os.environ, command="c5t attest")
    if refusal:
        raise AttestError(refusal)
    stat = run_git(
        ["diff", "--stat", request.base_commit, tree],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    print(f"signing {request.base_commit}..{tree}:\n{stat.stdout or stat.stderr}")
    phrase = f"ATTEST {request.intent_id} {tree}"
    if input_fn(f"Type {phrase!r} to sign: ").strip() != phrase:
        raise AttestError("confirmation phrase mismatch")


def create_attestation(
    repo: Path,
    request: AttestationRequest,
    *,
    input_fn: Callable[[str], str] = input,
) -> Path:
    if any(forbidden_path(path) for path in request.allowed_paths):
        raise AttestError("allowed_paths may not include judge surface or code")
    tree = write_tree(repo)
    if request.tree_sha and tree != request.tree_sha:
        raise AttestError("the index changed while the judge ran; nothing was signed")
    _confirm(repo, request, tree, input_fn)
    record: dict[str, object] = {
        "intent_id": request.intent_id,
        "tree_sha": tree,
        "base_commit": request.base_commit,
        "judge_cmd": request.judge_cmd,
        "exit_code": request.exit_code,
        "passed": request.passed,
        "failed": request.failed,
        "reason": request.reason,
        "approved_by": getpass.getuser(),
        "approved_at": _now(),
        "allowed_paths": sorted(set(request.allowed_paths)),
    }
    record["mac"] = _sign(record, load_key(create=True))
    target = attestation_path(repo, request.intent_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def mark_used(repo: Path, intent_id: str) -> None:
    target = attestation_path(repo, intent_id)
    record = json.loads(target.read_text(encoding="utf-8"))
    if not verify_record(record):
        raise AttestError("cannot mark an unsigned attestation")
    marker = _used_marker(record)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(intent_id, encoding="utf-8")
    record["used_commit"] = _git_out(repo, "rev-parse", "HEAD")
    record["mac"] = _sign(record, load_key())
    target.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")
