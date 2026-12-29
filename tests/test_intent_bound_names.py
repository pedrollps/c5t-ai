"""Test intent bound names, including function and class names."""

from __future__ import annotations

import ast

from c5t.verification.loop import intent


def _statement(source: str) -> ast.stmt:
    return ast.parse(source).body[0]


def test_function_and_class_names() -> None:
    assert intent._node_bound_names(_statement("def f(): pass")) == {"f"}
    assert intent._node_bound_names(_statement("async def f(): pass")) == {"f"}
    assert intent._node_bound_names(_statement("class C: pass")) == {"C"}


def test_import_names() -> None:
    assert intent._node_bound_names(_statement("import a.b")) == {"a"}
    assert intent._node_bound_names(_statement("import a.b as c")) == {"c"}
    assert intent._node_bound_names(_statement("import a as b, c")) == {"b", "c"}
    assert intent._node_bound_names(_statement("from x import y as z")) == {"z"}
    assert intent._node_bound_names(_statement("from x import a, b as c")) == {"a", "c"}
    assert intent._node_bound_names(_statement("from x import *")) == set()


def test_assignment_names() -> None:
    assert intent._node_bound_names(_statement("x = 1")) == {"x"}
    assert intent._node_bound_names(_statement("x, y = (1, 2)")) == {"x", "y"}
    assert intent._node_bound_names(_statement("[x, y] = (1, 2)")) == {"x", "y"}
    assert intent._node_bound_names(_statement("x: int = 1")) == {"x"}


def test_unbound_statement_and_target_helpers() -> None:
    assert intent._node_bound_names(_statement("pass")) == set()
    assert intent._target_names(_statement("x, y = (1, 2)").targets[0]) == {"x", "y"}
    assert intent._target_names(ast.Constant(value=1)) == set()
