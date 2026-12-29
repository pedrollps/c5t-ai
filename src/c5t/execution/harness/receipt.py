"""Builds and writes the run receipt (c5t.harness.run.v1) the judge reads after a bridge run.

The receipt holds hashes of the prompt, the answer and the logs, never their text, so it can
sit next to the project. It records the tool's version, exit code and model so a run can be
reproduced and two runs compared.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_file

SCHEMA = "c5t.harness.run.v1"
ERROR_MAX = 300


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def short_error(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= ERROR_MAX else text[: ERROR_MAX - 3] + "..."


def write(run_dir: Path, receipt: dict[str, Any]) -> Path:
    """receipt.json with a self hash over everything else, so a hand edit shows."""
    body = {k: v for k, v in receipt.items() if k not in ("receipt_sha256", "schema")}
    final = {
        **body,
        "schema": SCHEMA,
        "receipt_sha256": hashlib.sha256(canonical(body)).hexdigest(),
    }
    path = run_dir / "receipt.json"
    path.write_bytes(canonical(final) + b"\n")
    return path


def check(path: Path) -> list[str]:
    """Problems in a written receipt; empty means its self hash and file hashes hold."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return ["receipt is missing or not JSON"]
    problems = []
    body = {k: v for k, v in data.items() if k not in ("receipt_sha256", "schema")}
    if data.get("schema") != SCHEMA:
        problems.append(f"schema is not {SCHEMA}")
    if hashlib.sha256(canonical(body)).hexdigest() != data.get("receipt_sha256"):
        problems.append("receipt_sha256 does not match (edited after writing)")
    for name, digest in (data.get("artifacts") or {}).items():
        if digest is not None and sha256_file(path.parent / name) != digest:
            problems.append(f"{name} changed after the run")
    return problems
