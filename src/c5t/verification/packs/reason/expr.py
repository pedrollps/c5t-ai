"""Turn a requirement's text formula into a Z3 term, allowing only arithmetic and logic.

A formula is a Python expression over the declared variables: numbers, + - * /, unary -,
comparisons (chains too), and, or, not, and implies(a, b). Anything else (calls, attributes,
subscripts, names that aren't declared) is refused, so a requirements file can't run code.
"""

from __future__ import annotations

import ast
import operator
from typing import Any

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_CMP = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


class FormulaError(ValueError):
    """A formula uses something that isn't arithmetic or logic over declared variables."""


def to_z3(text: str, names: dict[str, Any], z3: Any) -> Any:
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"not a formula: {text!r}") from exc
    return _node(tree.body, names, z3)


def _node(node: ast.AST, names: dict[str, Any], z3: Any) -> Any:
    for test, build in _RULES:
        if test(node):
            return build(node, names, z3)
    raise FormulaError(f"not allowed in a formula: {ast.unparse(node)!r}")


def _number(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    )


def _name(node: ast.Name, names: dict[str, Any], z3: Any) -> Any:
    if node.id not in names:
        raise FormulaError(f"unknown name {node.id!r} (declare it under [vars])")
    return names[node.id]


def _bool_op(node: ast.BoolOp, names: dict[str, Any], z3: Any) -> Any:
    parts = [_node(v, names, z3) for v in node.values]
    return z3.And(*parts) if isinstance(node.op, ast.And) else z3.Or(*parts)


def _implies(node: ast.Call, names: dict[str, Any], z3: Any) -> Any:
    a, b = (_node(arg, names, z3) for arg in node.args)
    return z3.Implies(a, b)


def _compare(node: ast.Compare, names: dict[str, Any], z3: Any) -> Any:
    left, parts = _node(node.left, names, z3), []
    for op, right_node in zip(node.ops, node.comparators, strict=True):
        if type(op) not in _CMP:
            raise FormulaError(f"comparison not allowed: {ast.unparse(node)!r}")
        right = _node(right_node, names, z3)
        parts.append(_CMP[type(op)](left, right))
        left = right
    return parts[0] if len(parts) == 1 else z3.And(*parts)


def _is_implies(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "implies"
        and len(node.args) == 2
        and not node.keywords
    )


def _binary(node: ast.BinOp, names: dict[str, Any], z3: Any) -> Any:
    return _BIN[type(node.op)](_node(node.left, names, z3), _node(node.right, names, z3))


_RULES = (
    (_number, lambda n, names, z3: z3.RealVal(str(n.value))),
    (lambda n: isinstance(n, ast.Name), _name),
    (lambda n: isinstance(n, ast.BinOp) and type(n.op) in _BIN, _binary),
    (
        lambda n: isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub),
        lambda n, names, z3: -_node(n.operand, names, z3),
    ),
    (
        lambda n: isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not),
        lambda n, names, z3: z3.Not(_node(n.operand, names, z3)),
    ),
    (lambda n: isinstance(n, ast.BoolOp), _bool_op),
    (lambda n: isinstance(n, ast.Compare), _compare),
    (_is_implies, _implies),
)
