"""Checks call records against the c5t.call.v1 JSON Schema with jsonschema."""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

from . import call_log


@cache
def schema() -> dict[str, Any]:
    text = resources.files("c5t.core").joinpath("schemas/call.v1.json").read_text("utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


@cache
def _validator() -> Any:
    """Built once per process; jsonschema (50 to 70 ms to import) loads on the first check."""
    import jsonschema

    return jsonschema.Draft202012Validator(schema())


def problems(record: dict[str, Any]) -> list[str]:
    """Schema problems in one full line (with schema, id, ts, prev_sha256); empty = valid."""
    validator = _validator()
    found = sorted(validator.iter_errors(record), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(map(str, e.absolute_path)) or '(top)'}: {e.message}" for e in found]


def check_file(path: Path) -> list[str]:
    """Chain problems plus schema problems for every line of a call log."""
    out = call_log.verify(path)
    for number, line in enumerate(call_log.read(path), start=1):
        out.extend(f"record {number}: {p}" for p in problems(line))
    return out
