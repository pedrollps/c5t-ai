"""Test-change diffs, the judge surface and base test preparation.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import fnmatch
import os
import shlex
import shutil
from collections.abc import Sequence
from pathlib import Path

from .intent_model import (
    JUDGE_SURFACE,
    IntentVerificationError,
)
from .intent_paths import (
    _changed_paths,
    _diff_entries,
    _git,
)

__all__ = [
    "_COPY_CHARS",
    "_SKIP_CHARS",
    "_apply_base_test_change",
    "_base_test_changes",
    "_declared_plugins",
    "_diff_changes",
    "_is_judge_surface",
    "_local_plugin_paths",
    "_normalized_path",
    "_plugin_candidates",
    "_prepare_base_tests",
    "_surface_paths",
    "_untracked_test_changes",
]


_SKIP_CHARS = frozenset("TU")
_COPY_CHARS = frozenset("AMRC?")


def _diff_changes(stdout: str) -> list[tuple[str, str, str | None]]:
    tokens = iter(stdout.split("\0"))
    changes: list[tuple[str, str, str | None]] = []
    for status in tokens:
        if not status:
            continue
        if status[0] in "RC":
            old = next(tokens, "")
            path = next(tokens, "")
            changes.append((status, path, old if status[0] == "R" else None))
        else:
            changes.append((status, next(tokens, ""), None))
    return changes


def _untracked_test_changes(repo: Path) -> list[tuple[str, str, None]]:
    result = _git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", "tests")
    if result.returncode != 0:
        raise IntentVerificationError(f"git ls-files failed: {result.stderr.strip()}")
    return [("??", path, None) for path in result.stdout.split("\0") if path]


def _base_test_changes(
    repo: Path, base_sha: str, *, cached: bool = False
) -> list[tuple[str, str, str | None]]:
    args = ["diff", "--name-status", "-z", "-M"]
    if cached:
        args.append("--cached")
    args.extend([base_sha, "--", "tests"])
    result = _git(repo, *args)
    if result.returncode != 0:
        raise IntentVerificationError(f"git diff failed: {result.stderr.strip()}")
    changes = _diff_changes(result.stdout)
    if cached:
        return changes
    changes.extend(_untracked_test_changes(repo))
    return changes


def _normalized_path(path: str) -> str:
    return path.replace("\\", "/").casefold()


def _is_judge_surface(path: str) -> bool:
    """True for a path the base judge is made of; the base version of this rule decides."""
    normalized = _normalized_path(os.path.normpath(_normalized_path(path)))
    return any(fnmatch.fnmatchcase(normalized, pattern) for pattern in JUDGE_SURFACE)


def _plugin_sources(tests: Sequence[str]) -> list[str]:
    sources = [*tests]
    extra = os.environ.get("PYTEST_ADDOPTS")
    if extra:
        sources.append(extra)
    return sources


def _local_plugin_name(name: str) -> bool:
    return bool(name) and not name.startswith("no:") and ":" not in name


def _declared_plugins(tests: Sequence[str]) -> tuple[str, ...]:
    """Local `-p module`/`-pmodule` plugins declared by the intent's test commands."""
    # shortcut: `-p` in a config file's addopts (pytest.ini, tox.ini, setup.cfg, pyproject) is
    # not scanned; a changed config is surface anyway, but an unchanged one that loads a changed
    # local plugin is missed. Upgrade: parse the base config's addopts here.
    names: set[str] = set()
    for command in _plugin_sources(tests):
        try:
            argv = shlex.split(command, posix=True)
        except ValueError:
            continue
        for index, word in enumerate(argv):
            if word == "-p" and index + 1 < len(argv):
                names.add(argv[index + 1])
            elif word.startswith("-p") and len(word) > 2:
                names.add(word[2:])
    return tuple(sorted(name for name in names if _local_plugin_name(name)))


def _plugin_candidates(name: str) -> tuple[str, ...]:
    dotted = name.replace(".", "/")
    return tuple(
        dict.fromkeys(
            (
                f"{dotted}.py",
                f"{dotted}/__init__.py",
                f"tests/{dotted}.py",
                f"tests/{dotted}/__init__.py",
                f"tests/{name.split('.')[0]}.py",
            )
        )
    )


def _local_plugin_paths(tests: Sequence[str], *roots: Path) -> tuple[str, ...]:
    """Repo-relative files of the local plugins the test commands reference."""
    found: list[str] = []
    for name in _declared_plugins(tests):
        for candidate in _plugin_candidates(name):
            if candidate not in found and any((root / candidate).is_file() for root in roots):
                found.append(candidate)
    return tuple(sorted(found))


def _surface_paths(
    repo: Path,
    base_sha: str,
    tests: Sequence[str],
    *,
    current_root: Path | None = None,
    judge_mode: bool = False,
) -> tuple[str, ...]:
    """Changed paths of S (index for the judge, worktree otherwise) that are judge surface."""
    if judge_mode:
        entries = _diff_entries(repo, base_sha, cached=True)
        changed = {
            candidate
            for _status, path, old, _src in entries
            for candidate in (path, old)
            if candidate
        }
    else:
        changed = set(_changed_paths(repo, base_sha))
    root = current_root or repo
    plugin_paths = _local_plugin_paths(tests, root, repo)
    hits = {path for path in changed if _is_judge_surface(path)}
    hits.update(path for path in plugin_paths if path in changed)
    return tuple(sorted(hits))


def _apply_base_test_change(
    source_root: Path,
    base_wt: Path,
    status: str,
    path: str,
    old: str | None,
) -> None:
    if old:
        (base_wt / old).unlink(missing_ok=True)
    target = base_wt / path
    if "D" in status:
        if target.is_file():
            target.unlink()
        return
    if _COPY_CHARS.intersection(status) and (source_root / path).is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_root / path, target)


def _prepare_base_tests(
    repo: Path,
    base_wt: Path,
    base_sha: str,
    *,
    source_root: Path | None = None,
    cached: bool = False,
) -> tuple[str, ...]:
    """Copy S's common test files into the base worktree (needed for red-first).

    Judge surface is never copied: a conftest, pytest config or plugin coming from S would
    make the base run S's code. Skipped surface paths are returned so the caller can turn a
    base collection error into INDETERMINATE instead of a FAIL.
    """
    source = source_root or repo
    skipped: list[str] = []
    for status, path, old in _base_test_changes(repo, base_sha, cached=cached):
        if _SKIP_CHARS.intersection(status) or status in {"AA", "DD"}:
            continue
        if _is_judge_surface(path):
            skipped.append(path)
            continue
        _apply_base_test_change(source, base_wt, status, path, old)
    return tuple(sorted(skipped))
