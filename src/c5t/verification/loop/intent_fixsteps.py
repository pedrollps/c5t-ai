"""Fix verification steps and their context.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import os
from collections.abc import Sequence
from pathlib import Path, PurePath
from typing import cast

from .intent_model import (
    INDETERMINATE,
    IntentVerificationError,
    Proof,
    VerifyOutcome,
    _FixContext,
)
from .intent_paths import (
    _base_worktree,
    _git,
)
from .intent_probe import (
    _base_problem,
    _current_problem,
    _run_probe,
)
from .intent_record import (
    scope_sha,
)
from .intent_regression import REGRESSION_LIST, _list_only_grew
from .intent_scope import (
    _matches,
)
from .intent_surface import (
    _prepare_base_tests,
)
from .intent_testcheck import (
    _status_entries,
)

__all__ = [
    "_collect_issue",
    "_dirty_outcome",
    "_dirty_outside_scope",
    "_entry_reason",
    "_first_result",
    "_is_within",
    "_judge_base_result",
    "_judge_current_result",
    "_judge_modules",
    "_judge_pair",
    "_judge_payload",
    "_missing_side",
    "_module_outcome",
    "_namespace_empty",
    "_origin_issue",
    "_origin_problem",
    "_pair_reason",
    "_payload_issue",
    "_record_fields",
    "_record_reason",
    "_record_relkeys",
    "_rel_key",
    "_side_imports",
    "_staged_outside_scope",
    "_step_base",
    "_step_current",
    "_step_dirty_after",
    "_step_dirty_before",
    "_step_package",
    "_step_scope",
    "_verified_outcome",
]


def _untracked_cache(status: str, path: str) -> bool:
    """An untracked ``__pycache__/*.pyc`` is Python's own cache, not a change (the owner, 13/12)."""
    parts = path.split("/")
    return status == "??" and path.endswith(".pyc") and "__pycache__" in parts[:-1]


def _grown_list(repo: Path, path: str, old: str, *, worktree: bool) -> bool:
    """The regression list, with no entry gone since ``old``, is never outside scope."""
    if path != REGRESSION_LIST:
        return False
    if not worktree:
        return _list_only_grew(repo, old)
    listed = repo / path
    return listed.exists() and _list_only_grew(repo, old, listed.read_text(encoding="utf-8"))


def _dirty_outside_scope(repo: Path, scope: Sequence[str]) -> list[str]:
    dirty: list[str] = []
    for status, path, old in _status_entries(repo):
        if _untracked_cache(status, path) or _grown_list(repo, path, "HEAD", worktree=True):
            continue
        for candidate in (path, old):
            if candidate and candidate.startswith(".c5t/attestations/"):
                continue
            if candidate and not any(_matches(candidate, entry) for entry in scope):
                dirty.append(candidate)
    return sorted(set(dirty))


def _is_within(candidate: PurePath, root: PurePath) -> bool:
    fold = str.casefold if os.name == "nt" else str
    base = tuple(fold(part) for part in root.parts)
    current = tuple(fold(part) for part in candidate.parts)
    if not base or len(current) < len(base):
        return False
    if fold(candidate.drive) != fold(root.drive):
        return False
    return current[: len(base)] == base


def _rel_key(resolved: Path, root: Path) -> str:
    root_path = PurePath(root)
    candidate_path = PurePath(resolved)
    parts = candidate_path.parts[len(root_path.parts) :]
    fold = str.casefold if os.name == "nt" else str
    return "/".join(fold(part) for part in parts)


def _entry_reason(raw: str, root: Path) -> str:
    if not raw.strip():
        return "origin_unresolvable"
    try:
        candidate = Path(raw).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return "origin_unresolvable"
    root_path = PurePath(root)
    candidate_path = PurePath(candidate)
    if not _is_within(candidate_path, root_path):
        return "origin_outside_worktree"
    if any(part.casefold() in {"test", "tests"} for part in _rel_key(candidate, root).split("/")):
        return "origin_under_test_dir"
    return ""


def _namespace_empty(paths: tuple[str, ...]) -> bool:
    if not paths:
        return False
    try:
        for raw in paths:
            path = Path(raw)
            if not path.is_dir():
                return False
            with os.scandir(path) as entries:
                if any(True for _ in entries):
                    return False
    except (OSError, ValueError):
        return False
    return True


def _record_fields(record: object) -> tuple[str | None, tuple[str, ...]] | None:
    if not isinstance(record, dict):
        return None
    table = cast(dict[str, object], record)
    if "file" not in table or "path" not in table:
        return None
    file = table.get("file")
    paths = table.get("path")
    if file is not None and not isinstance(file, str):
        return None
    if not isinstance(paths, list) or any(
        not isinstance(item, str) for item in cast(list[object], paths)
    ):
        return None
    return file, tuple(cast(list[str], paths))


def _record_reason(record: object, root: Path) -> str:
    fields = _record_fields(record)
    if fields is None:
        return "origin_unresolvable"
    file, raw_paths = fields
    if file is None and not raw_paths:
        return "synthetic_module"
    entries = (() if file is None else (file,)) + raw_paths
    for raw in entries:
        reason = _entry_reason(raw, root)
        if reason:
            return reason
    if file is None and _namespace_empty(raw_paths):
        return "namespace_empty"
    return ""


def _record_relkeys(record: object, root: Path) -> set[str]:
    fields = _record_fields(record)
    if fields is None:
        return set()
    file, paths = fields
    entries = (file,) if isinstance(file, str) and file else paths
    keys: set[str] = set()
    for raw in entries:
        try:
            keys.add(_rel_key(Path(raw).resolve(strict=True), root))
        except (OSError, RuntimeError, ValueError):
            continue
    return keys


def _side_imports(
    results: Sequence[tuple[int, dict[str, object] | None]],
    root: Path,
    packages: Sequence[str],
) -> dict[str, tuple[str, ...]]:
    acc: dict[str, set[str]] = {}
    for _, payload in results:
        if not isinstance(payload, dict):
            continue
        origins = payload.get("origins")
        if not isinstance(origins, dict):
            continue
        table = cast(dict[str, object], origins)
        for top in packages:
            record = table.get(top)
            if record is None:
                continue
            keys = _record_relkeys(record, root)
            if not keys:
                continue
            acc.setdefault(top, set()).update(keys)
    return {top: tuple(sorted(keys)) for top, keys in acc.items()}


def _pair_reason(base: dict[str, tuple[str, ...]], current: dict[str, tuple[str, ...]]) -> str:
    if not base or not current:
        return "package_not_imported"
    common = set(base) & set(current)
    if not common:
        return "imported_intersection_empty"
    for top in sorted(common):
        if base[top] != current[top]:
            return "origin_relpath_mismatch"
    return ""


def _origin_issue(
    payload: dict[str, object] | None,
    worktree: Path,
    expected: Sequence[str],
) -> tuple[str, str, object]:
    if payload is None:
        return "payload_missing", "", None
    origins = payload.get("origins")
    if not isinstance(origins, dict):
        return "payload_missing", "", None
    origin_table = cast(dict[str, object], origins)
    for name in sorted(origin_table):
        if name.split(".")[0] not in expected:
            continue
        record = origin_table[name]
        reason = _record_reason(record, worktree)
        if reason:
            return reason, name, record
    return "", "", None


def _origin_problem(  # pyright: ignore[reportUnusedFunction]  # usado por tests/test_intent.py
    payload: dict[str, object] | None,
    worktree: Path,
    expected: Sequence[str],
) -> str:
    return _origin_issue(payload, worktree, expected)[0]


def _payload_issue(results: Sequence[tuple[int, dict[str, object] | None]]) -> tuple[int, str]:
    for index, (_, payload) in enumerate(results):
        if payload is None or not isinstance(payload.get("origins"), dict):
            return index, "payload_missing"
    return -1, ""


def _first_result(
    results: list[tuple[int, dict[str, object] | None]],
) -> tuple[int | None, dict[str, object] | None]:
    return results[0] if results else (None, None)


def _collect_issue(
    results: Sequence[tuple[int, dict[str, object] | None]],
    root: Path,
    expected: Sequence[str],
) -> tuple[int, str, str, object]:
    for index, (_, payload) in enumerate(results):
        reason, module, record = _origin_issue(payload, root, expected)
        if reason:
            return index, reason, module, record
    return -1, "", "", None


def _step_package(ctx: _FixContext) -> VerifyOutcome | None:
    plan = ctx.plan
    if not plan.reason:
        return None
    return VerifyOutcome(
        "invalid",
        plan.detail,
        reason=plan.reason,
        packages_base=plan.base,
        packages_current=plan.current,
    )


def _staged_outside_scope(repo: Path, base_sha: str, scope: Sequence[str]) -> list[str]:
    result = _git(repo, "diff", "--cached", "--name-only", "-z", "--no-renames", base_sha)
    if result.returncode != 0:
        raise IntentVerificationError(f"git diff failed: {result.stderr.strip()}")
    return sorted(
        {
            path
            for path in result.stdout.split("\0")
            if path
            and not any(_matches(path, entry) for entry in scope)
            and not _grown_list(repo, path, base_sha, worktree=False)
        }
    )


def _dirty_outcome(ctx: _FixContext, *, after: bool) -> VerifyOutcome | None:
    if ctx.judge_mode:
        dirty = _staged_outside_scope(ctx.repo, ctx.base_sha, ctx.intent.scope)
    else:
        dirty = _dirty_outside_scope(ctx.repo, ctx.intent.scope)
    if not dirty:
        return None
    detail = f"worktree dirty outside scope: {', '.join(dirty)}"
    if after:
        detail = f"worktree dirty outside scope after tests: {', '.join(dirty)}"
    return VerifyOutcome("failed", detail, event={"dirty": dirty})


def _step_dirty_before(ctx: _FixContext) -> VerifyOutcome | None:
    return _dirty_outcome(ctx, after=False)


def _step_base(ctx: _FixContext) -> None:
    with _base_worktree(ctx.repo, ctx.base) as worktree:
        ctx.surface_skipped = _prepare_base_tests(
            ctx.repo,
            worktree,
            ctx.base_sha,
            source_root=ctx.current_root,
            cached=ctx.judge_mode,
        )
        results = _run_probe(
            ctx.intent.tests,
            worktree,
            ctx.runner,
            ctx.plan.base,
            plugin_source=ctx.probe_source,
        )
        index, reason, module, record = _collect_issue(results, worktree, ctx.plan.base)
        payload_index, payload_reason = _payload_issue(results)
        imports = (
            _side_imports(results, worktree, ctx.plan.base)
            if not payload_reason and not reason
            else {}
        )
    ctx.base_results = results
    ctx.base_rc = _first_result(ctx.base_results)[0]
    ctx.base_problem, ctx.base_failed = _base_problem(ctx.base_results)
    ctx.base_payload_index = payload_index
    ctx.base_payload_reason = payload_reason
    ctx.base_imports = imports
    if not ctx.base_payload_reason:
        ctx.base_module_index = index
        ctx.base_module_reason = reason
        ctx.base_module = module
        ctx.base_record = record


def _step_current(ctx: _FixContext) -> None:
    root = ctx.current_root or ctx.repo
    results = _run_probe(
        ctx.intent.tests,
        root,
        ctx.runner,
        ctx.plan.current,
        plugin_source=ctx.probe_source,
    )
    ctx.current_results = results
    ctx.current_rc = _first_result(results)[0]
    ctx.current_problem = _current_problem(results, ctx.base_failed)
    payload_index, payload_reason = _payload_issue(results)
    index, reason, module, record = _collect_issue(results, root, ctx.plan.current)
    imports = (
        _side_imports(results, root, ctx.plan.current) if not payload_reason and not reason else {}
    )
    ctx.current_payload_index = payload_index
    ctx.current_payload_reason = payload_reason
    ctx.current_imports = imports
    if not ctx.current_payload_reason:
        ctx.current_module_index = index
        ctx.current_module_reason = reason
        ctx.current_module = module
        ctx.current_record = record


def _judge_payload(ctx: _FixContext) -> VerifyOutcome | None:
    if ctx.base_payload_reason:
        return VerifyOutcome(
            "invalid",
            "probe payload missing",
            reason=ctx.base_payload_reason,
            base_rc=ctx.base_rc,
            packages_base=ctx.plan.base,
            packages_current=ctx.plan.current,
            side="base",
            command_index=ctx.base_payload_index,
            origins_null=True,
        )
    if ctx.current_payload_reason:
        return VerifyOutcome(
            "invalid",
            "probe payload missing",
            reason=ctx.current_payload_reason,
            base_rc=ctx.base_rc,
            current_rc=ctx.current_rc,
            packages_base=ctx.plan.base,
            packages_current=ctx.plan.current,
            side="current",
            command_index=ctx.current_payload_index,
            origins_null=True,
        )
    return None


def _module_outcome(
    ctx: _FixContext,
    *,
    side: str,
    reason: str,
    module: str,
    record: object,
    command_index: int,
) -> VerifyOutcome:
    return VerifyOutcome(
        "invalid",
        reason,
        reason=reason,
        base_rc=ctx.base_rc,
        current_rc=ctx.current_rc,
        packages_base=ctx.plan.base,
        packages_current=ctx.plan.current,
        side=side,
        command_index=command_index,
        module=module,
        record=record,
    )


def _judge_modules(ctx: _FixContext) -> VerifyOutcome | None:
    if ctx.base_module_reason:
        return _module_outcome(
            ctx,
            side="base",
            reason=ctx.base_module_reason,
            module=ctx.base_module,
            record=ctx.base_record,
            command_index=ctx.base_module_index,
        )
    if ctx.current_module_reason:
        return _module_outcome(
            ctx,
            side="current",
            reason=ctx.current_module_reason,
            module=ctx.current_module,
            record=ctx.current_record,
            command_index=ctx.current_module_index,
        )
    return None


def _judge_base_result(ctx: _FixContext) -> VerifyOutcome | None:
    if not ctx.base_problem:
        return None
    skipped = ctx.surface_skipped
    if skipped:
        # The base refused to copy S's conftest/config/plugin. Whatever the base then did
        # (collection error, setup error, or worse: green because the test needed S's
        # conftest), it is not evidence about S: INDETERMINATE, never FAIL and never PASS.
        return VerifyOutcome(
            INDETERMINATE,
            f"base withheld judge surface ({', '.join(skipped)}): {ctx.base_problem}",
            reason="judge_surface_changed",
            base_rc=ctx.base_rc,
            judge_surface_changed=True,
            surface_skipped=skipped,
            surface_paths=ctx.surface_paths,
        )
    return VerifyOutcome("failed", ctx.base_problem, base_rc=ctx.base_rc)


def _judge_current_result(ctx: _FixContext) -> VerifyOutcome | None:
    if ctx.current_problem:
        return VerifyOutcome(
            "failed",
            ctx.current_problem,
            base_rc=ctx.base_rc,
            current_rc=ctx.current_rc,
        )
    return None


def _step_scope(ctx: _FixContext) -> VerifyOutcome | None:
    source = "index" if ctx.judge_mode else "worktree"
    if scope_sha(ctx.repo, ctx.intent.scope, source=source) == ctx.scope_hash:
        return None
    return VerifyOutcome(
        "failed",
        "scope changed during verification",
        base_rc=ctx.base_rc,
        current_rc=ctx.current_rc,
    )


def _step_dirty_after(ctx: _FixContext) -> VerifyOutcome | None:
    return _dirty_outcome(ctx, after=True)


def _missing_side(
    base: dict[str, tuple[str, ...]], current: dict[str, tuple[str, ...]]
) -> str | None:
    if not base and not current:
        return "both"
    if not base:
        return "base"
    if not current:
        return "current"
    return None


def _judge_pair(ctx: _FixContext) -> VerifyOutcome | None:
    reason = _pair_reason(ctx.base_imports, ctx.current_imports)
    if not reason:
        return None
    return VerifyOutcome(
        "invalid",
        reason,
        reason=reason,
        base_rc=ctx.base_rc,
        current_rc=ctx.current_rc,
        packages_base=ctx.plan.base,
        packages_current=ctx.plan.current,
        side="pair",
        missing_side=_missing_side(ctx.base_imports, ctx.current_imports),
        imports_base={top: list(paths) for top, paths in ctx.base_imports.items()},
        imports_current={top: list(paths) for top, paths in ctx.current_imports.items()},
    )


def _verified_outcome(ctx: _FixContext) -> VerifyOutcome:
    detail = "red->green proven"
    if ctx.plan.bootstrap:
        detail += "; origin_config=bootstrap_from_head"
    payload = _first_result(ctx.current_results)[1]
    origins = payload.get("origins") if isinstance(payload, dict) else None
    if not isinstance(origins, dict):
        origins = None
    return VerifyOutcome(
        "verified",
        detail,
        base_rc=ctx.base_rc,
        current_rc=ctx.current_rc,
        proof=Proof(base_sha=ctx.base_sha, scope_sha=ctx.scope_hash),
        packages_base=ctx.plan.base,
        packages_current=ctx.plan.current,
        origins=cast(dict[str, object] | None, origins),
        origin_mode="sys_modules",
        kind="fix",
    )
