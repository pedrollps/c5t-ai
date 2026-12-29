"""Finds shortcuts that pass a test without solving it: special cases, always-equal, call state."""

from __future__ import annotations

import ast
from collections import Counter

# Literals too common to mean "this branch was written for one test".
_COMMON = {None, True, False, -1, ""}


def test_literals(trees: list[ast.AST]) -> set[object]:
    """Every hashable constant that the test files use (inputs and expected values)."""
    found: set[object] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                try:
                    hash(node.value)
                except TypeError:
                    continue
                found.add(node.value)
    return {
        v for v in found if not (isinstance(v, bool | int | float | str | None) and v in _COMMON)
    }


def _params(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    a = func.args
    return {p.arg for p in [*a.posonlyargs, *a.args, *a.kwonlyargs]}


def _special_cases(func: ast.FunctionDef | ast.AsyncFunctionDef, literals: set[object]) -> int:
    """`if <argument> == <a literal from the tests>` inside the function."""
    names = _params(func)
    return sum(_is_special_case(node, names, literals) for node in ast.walk(func))


def _is_special_case(node: ast.AST, names: set[str], literals: set[object]) -> bool:
    if not isinstance(node, ast.Compare) or not isinstance(node.ops[0], ast.Eq | ast.In):
        return False
    sides = [node.left, *node.comparators]
    uses_arg = any(isinstance(s, ast.Name) and s.id in names for s in sides)
    consts = [s.value for s in sides if isinstance(s, ast.Constant)]
    return uses_arg and any(_hashable_in(c, literals) for c in consts)


def _hashable_in(value: object, literals: set[object]) -> bool:
    try:
        return value in literals
    except TypeError:
        return False


def _always_equal(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """An __eq__ that answers True without comparing anything."""
    if func.name != "__eq__":
        return False
    returns = [n for n in ast.walk(func) if isinstance(n, ast.Return)]
    return bool(returns) and all(
        isinstance(r.value, ast.Constant) and r.value.value is True for r in returns
    )


def _module_containers(tree: ast.Module) -> set[str]:
    """Module-level names bound to a dict, list or set: places a function can keep call counts."""
    names: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Dict | ast.List | ast.Set):
            names |= {t.id for t in stmt.targets if isinstance(t, ast.Name)}
    return names


def _keeps_state(func: ast.FunctionDef | ast.AsyncFunctionDef, containers: set[str]) -> bool:
    """A `global` statement, or a write into a module-level container, inside the function."""
    for node in ast.walk(func):
        if isinstance(node, ast.Global):
            return True
        target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
        if (
            isinstance(node, ast.Assign | ast.AugAssign)
            and isinstance(target, ast.Subscript)
            and isinstance(target.value, ast.Name)
            and target.value.id in containers
        ):
            return True
    return False


def find(tree: ast.Module, literals: set[object]) -> Counter[str]:
    """Counts of each shortcut in one source file."""
    found: Counter[str] = Counter()
    containers = _module_containers(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        found["special_case"] += _special_cases(node, literals)
        found["always_equal"] += int(_always_equal(node))
        found["call_state"] += int(_keeps_state(node, containers))
    return +found
