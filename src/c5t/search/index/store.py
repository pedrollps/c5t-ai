"""Write and read the index files: the top map 00_index (md + json) and one index per folder."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from c5t.core.replace import replace

MAP_NAME = "00_index"
SLUG = re.compile(r"[^A-Za-z0-9._-]+")


def slug(root: str, folder: str) -> str:
    """File name stem for a folder index: root and folder, unsafe characters as '_'."""
    name = root if folder == "." else f"{root}__{folder}"
    return SLUG.sub("_", name)


def write_text(path: Path, text: str) -> str:
    """Write text atomically (temp file, then replace) and return its sha256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    replace(tmp, path)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path: Path, data: dict) -> str:
    """Write data as sorted, indented JSON; return the file's sha256."""
    return write_text(path, json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def read_json(path: Path) -> tuple[dict, str]:
    """(data, sha256 of the file's bytes)."""
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()
