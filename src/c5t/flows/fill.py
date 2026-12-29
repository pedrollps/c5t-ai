"""Fills a step's {placeholders}: python, root, run, flow, param, path, out, answer, by, note."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

HOLE = re.compile(r"\{([a-z_]+)(?:\.([A-Za-z0-9_-]+))?\}")


class FillError(KeyError):
    """A placeholder with no value yet."""


def python() -> str:
    return os.environ.get("C5T_FLOWS_PYTHON") or sys.executable


def fill(text: str, ctx: dict) -> str:
    def one(m: re.Match) -> str:
        kind, key = m.group(1), m.group(2)
        if key is None and kind in ("python", "root", "run", "flow"):
            return python() if kind == "python" else str(ctx[kind])
        table = {
            "param": ctx["params"],
            "path": ctx["paths"],
            "out": ctx["outs"],
            "answer": ctx["answers"],
            "by": ctx["by"],
            "note": ctx["notes"],
        }.get(kind)
        if table is None or key not in table:
            raise FillError(f"{{{kind}.{key}}} has no value yet")
        value = table[key]
        return str(Path(ctx["root"]) / value) if kind == "path" else str(value)

    return HOLE.sub(one, text)
