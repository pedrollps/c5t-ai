"""Rules for test changes: paths, AST checks, violations.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import ast
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from . import antigaming
from .intent_model import (
    _BUILTIN_NAMES,
    _RESERVED_NAMES,
    GitError,
    IntentVerificationError,
    VerifyOutcome,
    _FixContext,
)
from .intent_paths import (
    _changed_paths,
    _diff_entries,
    _git,
)
from .intent_regression import _registered, _regression_findings
from .intent_surface import (
    _surface_paths,
)

__all__ = [
    "_DEF_NODES",
    "_AstBase",
    "_antigaming_findings",
    "_ast_issues",
    "_base_context",
    "_base_paths",
    "_blob_text",
    "_bound_names",
    "_call_is_safe",
    "_changed_paths_set",
    "_class_body_safe",
    "_content_issues",
    "_decorator_safe",
    "_dedupe_issues",
    "_def_issue",
    "_diff_path_issues",
    "_filter_indexed",
    "_first_def_index",
    "_fixture_safe",
    "_import_from_issue",
    "_import_issue",
    "_import_roots",
    "_index_text",
    "_is_conftest_path",
    "_is_non_py_test_path",
    "_is_package_init",
    "_is_pytest_attr",
    "_is_test_path",
    "_match_base",
    "_matched_defs",
    "_matched_names",
    "_name_issue",
    "_new_node_issue",
    "_new_node_issues",
    "_node_bound_names",
    "_path_issue",
    "_position_issue",
    "_registered",
    "_renamed_sources",
    "_skip_new",
    "_status_entries",
    "_status_source",
    "_step_judge_surface",
    "_stmt_dump",
    "_target_names",
    "_test_path_issues",
    "_test_violations",
    "_test_violations_index",
    "_untracked_issues",
    "_worktree_text",
]
_DEF_NODES: Final[tuple[type[ast.stmt], ...]] = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
)


def _status_entries(repo: Path) -> list[tuple[str, str, str]]:
    result = _git(repo, "status", "--porcelain", "-z", "--untracked-files=all")
    if result.returncode != 0:
        raise IntentVerificationError(f"git status failed: {result.stderr.strip()}")
    tokens = iter(result.stdout.split("\0"))
    entries: list[tuple[str, str, str]] = []
    for entry in tokens:
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        original = next(tokens, "") if status[0] in "RC" else ""
        old = original if status[0] == "R" else ""
        entries.append((status, path, old))
    return entries


def _is_test_path(path: str) -> bool:
    normalized = path.replace("\\", "/").casefold()
    if normalized == "conftest.py":
        return True
    return normalized.startswith("tests/") and normalized.endswith(".py")


def _is_conftest_path(path: str) -> bool:
    normalized = path.replace("\\", "/").casefold()
    return normalized == "conftest.py" or normalized.endswith("/conftest.py")


def _is_package_init(path: str) -> bool:
    normalized = path.replace("\\", "/").casefold()
    return normalized.startswith("tests/") and normalized.endswith("/__init__.py")


def _is_non_py_test_path(path: str) -> bool:
    normalized = path.replace("\\", "/").casefold()
    return normalized.startswith("tests/") and not normalized.endswith(".py")


def _path_issue(path: str, source: str, base_paths: set[str]) -> dict[str, str] | None:
    if _is_conftest_path(path):
        return {"path": path, "source": source, "kind": "conftest", "detail": ""}
    if _is_package_init(path):
        return {"path": path, "source": source, "kind": "package", "detail": ""}
    if _is_non_py_test_path(path) and path in base_paths:
        return {"path": path, "source": source, "kind": "non_py_changed", "detail": ""}
    return None


def _untracked_issues(repo: Path) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for status, path, _old in _status_entries(repo):
        if status != "??":
            continue
        issue = _path_issue(path, "worktree", set())
        if issue is not None and issue["kind"] in {"conftest", "package"}:
            issues.append(issue)
    return issues


def _filter_indexed(repo: Path, issues: list[dict[str, str]]) -> list[dict[str, str]]:
    indexed: set[str] = set()
    for status, path, old in _status_entries(repo):
        if status[0] in "TMADRC":
            indexed.add(path)
            if old:
                indexed.add(old)
    keys = {(issue["path"], issue["kind"]) for issue in issues if issue["source"] == "index"}
    return [
        issue
        for issue in issues
        if not (
            issue["source"] == "worktree"
            and issue["path"] in indexed
            and (issue["path"], issue["kind"]) in keys
        )
    ]


def _diff_path_issues(repo: Path, base_sha: str, base_paths: set[str]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    entries = _diff_entries(repo, base_sha, cached=False) + _diff_entries(
        repo, base_sha, cached=True
    )
    for status, path, old, source in entries:
        for candidate in (path, old):
            issue = _path_issue(candidate, source, base_paths)
            if issue is not None:
                issues.append(issue)
        if "T" in status:
            issues.append({"path": path, "source": source, "kind": "typechange", "detail": ""})
    issues.extend(_untracked_issues(repo))
    return _filter_indexed(repo, issues)


def _dedupe_issues(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str]] = set()
    result: list[dict[str, str]] = []
    for issue in issues:
        key = (issue["path"], issue["source"], issue["kind"])
        if key in seen:
            continue
        seen.add(key)
        result.append(issue)
    return result


def _base_paths(repo: Path, base_sha: str) -> set[str]:
    result = _git(repo, "ls-tree", "-r", "--name-only", "-z", base_sha)
    if result.returncode != 0:
        raise IntentVerificationError(f"git ls-tree failed: {result.stderr.strip()}")
    return {path for path in result.stdout.split("\0") if path}


def _blob_text(repo: Path, ref: str, path: str) -> str | None:
    result = _git(repo, "show", f"{ref}:{path}")
    if result.returncode != 0:
        return None
    return result.stdout


def _index_text(repo: Path, path: str) -> str | None:
    return _blob_text(repo, ":0", path)


def _worktree_text(repo: Path, path: str) -> str | None:
    target = repo / path
    if not target.is_file():
        return None
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "\x00"


def _stmt_dump(node: ast.stmt) -> str:
    return ast.dump(node, include_attributes=False)


def _target_names(target: ast.expr) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for item in target.elts:
            names.update(_target_names(item))
        return names
    return set()


def _node_bound_names(node: ast.stmt) -> set[str]:
    if isinstance(node, _DEF_NODES):
        return {node.name}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {
            alias.asname or alias.name.split(".")[0] for alias in node.names if alias.name != "*"
        }
    if isinstance(node, ast.Assign):
        names: set[str] = set()
        for target in node.targets:
            names.update(_target_names(target))
        return names
    if isinstance(node, ast.AnnAssign):
        return _target_names(node.target)
    return set()


def _bound_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        names.update(_node_bound_names(node))
    return names


def _name_issue(name: str, base_names: set[str]) -> tuple[str, str] | None:
    if name in _RESERVED_NAMES or name in _BUILTIN_NAMES:
        return "shadowed_name", name
    if name.casefold().startswith(("setup", "teardown", "pytest_")):
        return "forbidden_new_node", name
    if name in base_names:
        return "shadowed_name", name
    return None


def _new_node_issue(
    node: ast.stmt, base_names: set[str], base_roots: set[str]
) -> tuple[str, str] | None:
    if isinstance(node, ast.Import):
        return _import_issue(node, base_names, base_roots)
    if isinstance(node, ast.ImportFrom):
        return _import_from_issue(node, base_names)
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return _def_issue(node, base_names)
    return "forbidden_new_node", type(node).__name__


def _import_issue(
    node: ast.Import, base_names: set[str], base_roots: set[str]
) -> tuple[str, str] | None:
    for alias in node.names:
        name = alias.asname or alias.name.split(".")[0]
        issue = _name_issue(name, base_names)
        if issue is None:
            continue
        if issue[0] == "shadowed_name" and alias.asname is None and name in base_roots:
            continue
        return issue
    return None


def _import_from_issue(node: ast.ImportFrom, base_names: set[str]) -> tuple[str, str] | None:
    if node.module == "__future__":
        return "forbidden_new_node", "future import is not allowed"
    for alias in node.names:
        if alias.name == "*":
            return "forbidden_new_node", "import * is not allowed"
        issue = _name_issue(alias.asname or alias.name, base_names)
        if issue is not None:
            return issue
    return None


def _def_issue(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, base_names: set[str]
) -> tuple[str, str] | None:
    issue = _name_issue(node.name, base_names)
    if issue is not None:
        return issue
    if not all(_decorator_safe(item) for item in node.decorator_list):
        return "forbidden_new_node", "unsafe decorator"
    if not isinstance(node, ast.ClassDef):
        return None
    if node.bases or node.keywords:
        return "forbidden_new_node", "unsafe class decorator"
    if not _class_body_safe(node):
        return "forbidden_new_node", "unsafe class body"
    return None


def _is_pytest_attr(node: ast.expr, attr: str) -> bool:
    if attr == "fixture":
        return (
            isinstance(node, ast.Attribute)
            and node.attr == "fixture"
            and isinstance(node.value, ast.Name)
            and node.value.id == "pytest"
        )
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "mark"
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == "pytest"
    )


def _decorator_safe(node: ast.expr) -> bool:
    if isinstance(node, ast.Attribute):
        return _is_pytest_attr(node, "fixture") or _is_pytest_attr(node, "mark")
    if not isinstance(node, ast.Call) or not _call_is_safe(node):
        return False
    if _is_pytest_attr(node.func, "fixture"):
        return _fixture_safe(node)
    return _is_pytest_attr(node.func, "mark")


def _call_is_safe(node: ast.Call) -> bool:
    return all(isinstance(arg, ast.Constant) for arg in node.args) and all(
        keyword.arg is not None and isinstance(keyword.value, ast.Constant)
        for keyword in node.keywords
    )


def _fixture_safe(node: ast.Call) -> bool:
    return not any(
        keyword.arg == "autouse"
        and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is False)
        for keyword in node.keywords
    )


def _class_body_safe(node: ast.ClassDef) -> bool:
    for statement in node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not all(_decorator_safe(item) for item in statement.decorator_list):
                return False
            continue
        if isinstance(statement, ast.Pass):
            continue
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
            continue
        return False
    return True


def _import_roots(tree: ast.Module) -> set[str]:
    roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is None:
                    roots.add(alias.name.split(".")[0])
    return roots


def _match_base(
    base_dumps: Sequence[str], current_body: Sequence[ast.stmt]
) -> tuple[set[int], bool]:
    matched: set[int] = set()
    cursor = 0
    for index, node in enumerate(current_body):
        if cursor < len(base_dumps) and _stmt_dump(node) == base_dumps[cursor]:
            matched.add(index)
            cursor += 1
    return matched, cursor == len(base_dumps)


def _matched_defs(
    body: Sequence[ast.stmt], matched: set[int]
) -> list[tuple[int, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]]:
    return [
        (index, node)
        for index, node in enumerate(body)
        if index in matched and isinstance(node, _DEF_NODES)
    ]


def _matched_names(body: Sequence[ast.stmt], matched: set[int]) -> set[str]:
    return {node.name for _index, node in _matched_defs(body, matched)}


def _first_def_index(body: Sequence[ast.stmt], matched: set[int]) -> int:
    defs = _matched_defs(body, matched)
    return defs[0][0] if defs else len(body)


def _position_issue(
    node: ast.stmt, index: int, first_def: int, last_base: int
) -> tuple[str, str] | None:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        if index >= first_def:
            return "forbidden_new_node", "import after first test"
        return None
    if index <= last_base:
        return "forbidden_new_node", "new definition before existing tests"
    return None


def _skip_new(node: ast.stmt, base_def_names: set[str], matched_names: set[str]) -> bool:
    return (
        isinstance(node, _DEF_NODES)
        and node.name in base_def_names
        and node.name not in matched_names
    )


@dataclass(frozen=True)
class _AstBase:
    names: set[str]
    def_names: set[str]
    roots: set[str]


def _base_context(tree: ast.Module) -> _AstBase:
    return _AstBase(
        _bound_names(tree),
        {node.name for node in tree.body if isinstance(node, _DEF_NODES)},
        _import_roots(tree),
    )


def _new_node_issues(
    body: Sequence[ast.stmt],
    matched: set[int],
    base: _AstBase,
    first_def: int,
    last_base: int,
) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    matched_names = _matched_names(body, matched)
    for index, node in enumerate(body):
        if index in matched or _skip_new(node, base.def_names, matched_names):
            continue
        issue = _new_node_issue(node, base.names, base.roots) or _position_issue(
            node, index, first_def, last_base
        )
        if issue is not None:
            issues.append(issue)
    return issues


def _ast_issues(base_tree: ast.Module, current_tree: ast.Module) -> list[tuple[str, str]]:
    base_dumps = [_stmt_dump(node) for node in base_tree.body]
    matched, complete = _match_base(base_dumps, current_tree.body)
    issues: list[tuple[str, str]] = (
        [] if complete else [("changed_node", "existing top-level statement changed")]
    )
    base = _base_context(base_tree)
    first_def = _first_def_index(current_tree.body, matched)
    last_base = max(matched) if matched else -1
    issues.extend(_new_node_issues(current_tree.body, matched, base, first_def, last_base))
    return issues


def _content_issues(
    path: str, source: str, base_text: str, current_text: str | None
) -> list[dict[str, str]]:
    if current_text is None:
        return [{"path": path, "source": source, "kind": "deleted", "detail": ""}]
    if current_text == base_text:
        return []
    try:
        base_tree = ast.parse(base_text)
        current_tree = ast.parse(current_text)
    except (SyntaxError, UnicodeDecodeError, ValueError, TypeError):
        return [{"path": path, "source": source, "kind": "unparseable", "detail": ""}]
    return [
        {"path": path, "source": source, "kind": kind, "detail": detail}
        for kind, detail in _ast_issues(base_tree, current_tree)
    ]


def _status_source(status: str) -> str:
    if status == "??" or status[0] in " ?" or status[1] != " ":
        return "worktree"
    return "index"


def _renamed_sources(entries: Sequence[tuple[str, str, str]]) -> dict[str, str]:
    renamed: dict[str, str] = {}
    for status, _path, old in entries:
        if "R" in status and old:
            renamed[old] = _status_source(status)
    return renamed


def _changed_paths_set(
    repo: Path, base_sha: str, entries: Sequence[tuple[str, str, str]]
) -> set[str]:
    changed = set(_changed_paths(repo, base_sha))
    for _status, path, old in entries:
        changed.update(candidate for candidate in (path, old) if candidate)
    return changed


def _test_path_issues(
    repo: Path,
    base_sha: str,
    path: str,
    renamed: dict[str, str],
    typechanged: set[str],
) -> list[dict[str, str]]:
    if path in renamed:
        return [{"path": path, "source": renamed[path], "kind": "renamed", "detail": ""}]
    if path in typechanged or _is_conftest_path(path) or _is_package_init(path):
        return []
    base_text = _blob_text(repo, base_sha, path)
    if base_text is None:
        return []
    return _content_issues(
        path, "worktree", base_text, _worktree_text(repo, path)
    ) + _content_issues(path, "index", base_text, _index_text(repo, path))


def _test_violations(repo: Path, base_sha: str) -> list[dict[str, str]]:
    entries = _status_entries(repo)
    base_all = _base_paths(repo, base_sha)
    base_paths = sorted(path for path in base_all if _is_test_path(path))
    issues = _diff_path_issues(repo, base_sha, base_all)
    changed = _changed_paths_set(repo, base_sha, entries)
    renamed = _renamed_sources(entries)
    typechanged = {path for status, path, _old in entries if "T" in status}
    for path in base_paths:
        if path in changed:
            issues.extend(_test_path_issues(repo, base_sha, path, renamed, typechanged))
    return _dedupe_issues(issues)


def _test_violations_index(repo: Path, base_sha: str) -> list[dict[str, str]]:
    entries = _diff_entries(repo, base_sha, cached=True)
    base_all = _base_paths(repo, base_sha)
    base_tests = {path for path in base_all if _is_test_path(path)}
    changed: set[str] = set()
    issues: list[dict[str, str]] = []
    for status, path, old, source in entries:
        for candidate in (path, old):
            if candidate:
                changed.add(candidate)
                issue = _path_issue(candidate, source, base_all)
                if issue is not None:
                    issues.append(issue)
        if "T" in status:
            issues.append({"path": path, "source": source, "kind": "typechange", "detail": ""})
    for path in sorted(base_tests & changed):
        base_text = _blob_text(repo, base_sha, path)
        if base_text is not None:
            issues.extend(_content_issues(path, "index", base_text, _index_text(repo, path)))
    return _dedupe_issues(issues)


def _step_judge_surface(ctx: _FixContext) -> VerifyOutcome | None:
    """D1: record the surface change; `_surface_verdict` decides how it reaches the verdict."""
    ctx.surface_paths = _surface_paths(
        ctx.repo,
        ctx.base_sha,
        ctx.intent.tests,
        current_root=ctx.current_root,
        judge_mode=ctx.judge_mode,
    )
    return None


def _antigaming_findings(repo: Path, base_sha: str) -> list[str]:
    """B8 findings, unparsable files and touched regression tests, staged against the base."""
    names = _git(repo, "diff", "--cached", "--name-only", "--diff-filter=AMR", base_sha)
    if names.returncode != 0:
        raise GitError("git_diff_failed", names.stderr.strip())
    changes: dict[str, tuple[antigaming.Source | None, antigaming.Source]] = {}
    for path in (line for line in names.stdout.splitlines() if line.endswith(".py")):
        base = _git(repo, "show", f"{base_sha}:{path}")
        staged = _git(repo, "show", f":{path}")
        if staged.returncode != 0:
            raise GitError("git_show_failed", staged.stderr.strip())
        changes[path] = (base.stdout if base.returncode == 0 else None, staged.stdout)
    report = antigaming.check_files(changes)
    return (
        [f"{item.path}:{item.line} {item.rule}" for item in report.findings]
        + [f"unparsable {item}" for item in report.unparsable]
        + _regression_findings(repo, base_sha)
    )
