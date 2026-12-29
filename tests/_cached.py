"""Build a test directory (git repo, seeded tree) once per process, copy it per test.

Each ``git`` subprocess costs tens of milliseconds on Windows and the repo builders
in this suite run five to eight of them per test. ``copy_cached`` runs a builder once
per distinct argument set into a private template and then copies that tree, so
every test still gets its own fresh, identical directory.
"""

from __future__ import annotations

import atexit
import functools
import shutil
import tempfile
from collections.abc import Callable, Hashable
from pathlib import Path
from typing import Any

_ROOT = Path(tempfile.mkdtemp(prefix="c5t-test-templates-"))
atexit.register(shutil.rmtree, _ROOT, ignore_errors=True)


def _remap(value: Any, template: Path, target: Path) -> Any:
    if isinstance(value, Path) and value.is_relative_to(template):
        return target / value.relative_to(template)
    if isinstance(value, tuple):
        items: tuple[Any, ...] = value  # pyright: ignore[reportUnknownVariableType]
        return tuple(_remap(item, template, target) for item in items)
    return value


def copy_cached[R](build: Callable[..., R]) -> Callable[..., R]:
    """Wrap ``build(path, *args, **kwargs)``; Paths in its result follow the copy.

    The builder must only write under ``path`` and its result must not depend on
    anything but its (hashable) arguments.
    """
    cache: dict[Hashable, tuple[Path, R]] = {}

    @functools.wraps(build)
    def wrapper(path: Path, *args: Hashable, **kwargs: Hashable) -> R:
        exists = path.exists()
        key = (exists, args, tuple(sorted(kwargs.items())))
        if key not in cache:
            template = Path(tempfile.mkdtemp(dir=_ROOT)) / path.name
            if exists:
                template.mkdir()
            cache[key] = (template, build(template, *args, **kwargs))
        template, result = cache[key]
        shutil.copytree(template, path, dirs_exist_ok=exists)
        return _remap(result, template, path)

    return wrapper
