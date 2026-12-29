"""Cuts the source of named functions and classes out of Python files (slice by symbol, ast).

`Class.method` names a method. A name that isn't in the file is reported as missing, never
guessed. Only the lines of the symbol (with its decorators) come back, so a session gets the
code it needs without whole files.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Slice:
    file: str
    name: str
    start: int  # 1-based, first decorator line
    end: int
    text: str


Defs = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


def _find(body: list[ast.stmt], parts: list[str]) -> Defs | None:
    for node in body:
        if isinstance(node, Defs) and node.name == parts[0]:
            if len(parts) == 1:
                return node
            return _find(node.body, parts[1:]) if isinstance(node, ast.ClassDef) else None
    return None


def slice_symbols(
    path: Path, names: list[str], label: str | None = None
) -> tuple[list[Slice], list[str]]:
    """(slices found, names missing). Raises SyntaxError for a file that isn't valid Python."""
    source = path.read_text("utf-8")
    tree = ast.parse(source)
    lines = source.splitlines()
    found, missing = [], []
    for name in names:
        node = _find(tree.body, name.split("."))
        if node is None or node.end_lineno is None:
            missing.append(name)
            continue
        start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        text = "\n".join(lines[start - 1 : node.end_lineno])
        found.append(Slice(label or path.as_posix(), name, start, node.end_lineno, text))
    return found, missing
