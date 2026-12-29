"""Read a tool check's --input: a JSON object from a file or stdin, and the folder it came from."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def read_input(source: str) -> tuple[dict, Path]:
    """The input object, and the folder relative paths in it are read from ("-" = stdin, cwd)."""
    if source == "-":
        text, base = sys.stdin.read(), Path.cwd()
    else:
        path = Path(source)
        text, base = path.read_text("utf-8"), path.resolve().parent
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    return data, base
