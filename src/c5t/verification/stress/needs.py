"""Checks whether what a case needs (a program, a module, a folder, a variable) is here."""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
from pathlib import Path


def probe(need: str) -> bool:
    """`which:<exe>`, `module:<name>`, `path:<dir or file>` or `env:<VAR>` (set, not empty)."""
    kind, _, arg = need.partition(":")
    if kind == "which":
        return shutil.which(arg) is not None
    if kind == "module":
        return _imports(arg)
    if kind == "path":
        return Path(os.path.expandvars(arg)).exists()
    if kind == "env":
        return bool(os.environ.get(arg))
    raise ValueError(f"unknown need kind: {need}")


def _imports(name: str) -> bool:
    """True when the module is there and really imports (rtamt is there on 3.13 but breaks)."""
    if importlib.util.find_spec(name) is None:
        return False
    try:
        importlib.import_module(name)
    except Exception:  # any import failure means the need is not met
        return False
    return True


def missing(needs: tuple[str, ...]) -> list[str]:
    """The needs that are not met, in order."""
    return [n for n in needs if not probe(n)]
