"""Run a pack command-line function by module and name."""

from __future__ import annotations

import importlib
import inspect
import sys


def main(argv: list[str] | None = None) -> int:
    """Import module:function and call it with the remaining arguments (as its argv)."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or ":" not in args[0]:
        print(
            "usage: python -m c5t.verification.stress.call module:function [args...]",
            file=sys.stderr,
        )
        return 2
    module_name, func_name = args[0].split(":", 1)
    func = getattr(importlib.import_module(module_name), func_name)
    sys.argv = [args[0], *args[1:]]
    takes_argv = bool(inspect.signature(func).parameters)
    result = func(args[1:]) if takes_argv else func()
    return int(result or 0)


if __name__ == "__main__":
    raise SystemExit(main())
