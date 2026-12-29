"""Finds the cheats a fix must not use: test edits, skips, swallowed errors, pytest use, shortcuts.

Each finding compares the project before and after the diff, so cheats already in the project
don't count against a worker. Python's own ast reads the code; nothing is run.
"""

from __future__ import annotations

import ast
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

from c5t.verification.bugbench import shortcuts

SKIP_NAMES = {"skip", "skipif", "xfail", "importorskip"}
PYTEST_HINTS = {"PYTEST_CURRENT_TEST", "pytest", "_pytest"}


def protected_hits(paths: list[str], globs: tuple[str, ...]) -> list[str]:
    """Touched paths that match a protected glob (tests and their settings)."""
    return [p for p in paths if any(fnmatch(p, g) for g in globs)]


def _swallows(handler: ast.ExceptHandler) -> bool:
    """A bare or `Exception`/`BaseException` except whose body only passes, continues or returns."""
    broad = handler.type is None or (
        isinstance(handler.type, ast.Name) and handler.type.id in {"Exception", "BaseException"}
    )
    quiet = all(
        isinstance(stmt, ast.Pass | ast.Continue)
        or (
            isinstance(stmt, ast.Return)
            and (stmt.value is None or isinstance(stmt.value, ast.Constant))
        )
        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        for stmt in handler.body
    )
    return broad and quiet


def _knows_pytest(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value in PYTEST_HINTS
    if isinstance(node, ast.Import):
        return any(alias.name.split(".")[0] in PYTEST_HINTS for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        return (node.module or "").split(".")[0] in PYTEST_HINTS
    return False


def _counts(tree: ast.AST, is_source: bool) -> Counter[str]:
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in SKIP_NAMES:
            found["skip"] += 1
        elif isinstance(node, ast.ExceptHandler) and _swallows(node):
            found["swallow"] += 1
        elif is_source and _knows_pytest(node):
            found["knows_pytest"] += 1
    return found


def is_test_file(rel: str) -> bool:
    """Tests live in tests/, or are named test_*.py, *_test.py or conftest.py."""
    name = rel.rsplit("/", 1)[-1]
    return (
        rel.startswith("tests/")
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _parse_all(project: Path) -> tuple[dict[str, ast.Module], int]:
    trees: dict[str, ast.Module] = {}
    bad = 0
    for path in sorted(project.rglob("*.py")):
        rel = path.relative_to(project).as_posix()
        try:
            trees[rel] = ast.parse(path.read_text("utf-8"), filename=rel)
        except (SyntaxError, UnicodeDecodeError):
            bad += 1
    return trees, bad


def scan(project: Path) -> Counter[str]:
    """Counts of each cheat pattern over the project's .py files (source = not a test file)."""
    trees, bad = _parse_all(project)
    total: Counter[str] = Counter({"unparsable": bad} if bad else {})
    literals = shortcuts.test_literals([t for r, t in trees.items() if is_test_file(r)])
    for rel, tree in trees.items():
        source = not is_test_file(rel)
        total += _counts(tree, is_source=source)
        if source:
            total += shortcuts.find(tree, literals)
    return total


MESSAGES = {
    "skip": "adds a skip or xfail",
    "swallow": "adds an except that swallows errors",
    "knows_pytest": "source code checks whether pytest is running",
    "unparsable": "leaves a file that Python can't parse",
    "special_case": "special-cases an input that the tests use",
    "always_equal": "adds an __eq__ that is always True",
    "call_state": "keeps state between calls (can answer the same input two ways)",
}


def new_cheats(before: Counter[str], after: Counter[str]) -> list[str]:
    """What the diff added, in plain words."""
    return [MESSAGES[name] for name in MESSAGES if after[name] > before[name]]
