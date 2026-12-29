"""Evaluates one equation's right side with units (Pint): arithmetic and a few functions only."""

from __future__ import annotations

import ast
import math
from typing import Any

FUNCS = {
    "exp": math.exp,
    "log": math.log,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "atan": math.atan,
    "sqrt": None,
    "abs": None,
}
OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.Pow: lambda a, b: a**b,
}


class FormulaError(ValueError):
    """The formula uses something not allowed, or its units don't fit together."""


def _call(name: str, arg: Any, ureg: Any) -> Any:
    if name == "sqrt":
        return arg**0.5
    if name == "abs":
        return abs(arg)
    plain = arg.to("dimensionless").magnitude if hasattr(arg, "to") else float(arg)
    return FUNCS[name](plain) * ureg.dimensionless


def _constant(node: ast.Constant, walk: Any, ctx: dict) -> Any:
    if isinstance(node.value, bool) or not isinstance(node.value, int | float):
        raise FormulaError(f"not a number: {node.value!r}")
    return node.value


def _name(node: ast.Name, walk: Any, ctx: dict) -> Any:
    if node.id in ctx["names"]:
        return ctx["names"][node.id]
    if node.id in ("pi", "e"):
        return getattr(math, node.id)
    raise FormulaError(f"unknown name {node.id!r}")


MAX_POWER = 64  # a locked formula never needs more; this stops 10 ** 10 ** 10 from hanging


def _binop(node: ast.BinOp, walk: Any, ctx: dict) -> Any:
    if type(node.op) not in OPS:
        raise FormulaError("only + - * / ** are allowed")
    left, right = walk(node.left), walk(node.right)
    if isinstance(node.op, ast.Pow):
        exponent = right.to("dimensionless").magnitude if hasattr(right, "to") else right
        if abs(float(exponent)) > MAX_POWER:
            raise FormulaError(f"exponent {exponent} is larger than {MAX_POWER}")
    return OPS[type(node.op)](left, right)


def _unary(node: ast.UnaryOp, walk: Any, ctx: dict) -> Any:
    if not isinstance(node.op, ast.USub | ast.UAdd):
        raise FormulaError("only + and - signs are allowed")
    value = walk(node.operand)
    return -value if isinstance(node.op, ast.USub) else value


def _func(node: ast.Call, walk: Any, ctx: dict) -> Any:
    name = node.func.id if isinstance(node.func, ast.Name) else ""
    if name not in FUNCS:
        raise FormulaError(f"function not allowed: {name or '?'}")
    if len(node.args) != 1 or node.keywords:
        raise FormulaError(f"{name} takes one argument")
    return _call(name, walk(node.args[0]), ctx["ureg"])


HANDLERS = {
    ast.Constant: _constant,
    ast.Name: _name,
    ast.BinOp: _binop,
    ast.UnaryOp: _unary,
    ast.Call: _func,
}


def evaluate(text: str, names: dict[str, Any], ureg: Any) -> Any:
    """The value of `text` (e.g. "T_in * r_out / r_in") with `names` given as Pint quantities."""
    ctx = {"names": names, "ureg": ureg}

    def walk(node: ast.AST) -> Any:
        handler = HANDLERS.get(type(node))
        if handler is None:
            raise FormulaError(f"not allowed in a formula: {type(node).__name__}")
        return handler(node, walk, ctx)

    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"cannot read {text!r}") from exc
    return walk(tree.body)
