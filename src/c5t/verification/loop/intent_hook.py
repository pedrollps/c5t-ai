"""Hook payloads: which paths a tool call touches.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import os
import shlex
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Final, cast

from .intent_model import (
    EDIT_TOOLS,
    EDIT_TOOLS_BY_HOST,
    HOOK_HOSTS,
    READ_ONLY_TOOLS_BY_HOST,
    READ_TOOLS,
    SHELL_TOOLS,
    SHELL_TOOLS_BY_HOST,
    CheckResult,
    IntentValidationError,
)
from .intent_scope import (
    check_path,
)
from .intent_shell import (
    _SHELL_FORBIDDEN,
    _is_safe_c5t_command,
    _is_safe_complexipy_command,
    _is_safe_diff_cover_command,
    _is_safe_git_command,
    _is_safe_gitleaks_command,
    _is_safe_importlinter_command,
    _is_safe_lizard_command,
    _is_safe_pylint_command,
    _is_safe_pyright_command,
    _is_safe_pytest_command,
    _is_safe_python_command,
    _is_safe_ruff_command,
    _is_safe_vulture_command,
)

__all__ = [
    "_ARG_CONTAINERS",
    "_CODEX_DIRECTIVES",
    "_PATCH_KEYS",
    "_PATH_KEYS",
    "_TOOL_CHECKS",
    "_check_hook_paths",
    "_check_payload_cwd",
    "_check_shell_payload",
    "_codex_directive_path",
    "_codex_patch_paths",
    "_diff_git_paths",
    "_edits_paths",
    "_executable_name",
    "_hook_tool",
    "_host_tool_sets",
    "_is_repo_cwd",
    "_is_safe_shell_argv",
    "_mapping_from_payload",
    "_patch_paths",
    "_patch_values",
    "_path_value",
    "_path_values",
    "_payload_cwd_values",
    "_require_codex_bounds",
    "_shell_argv",
    "_unified_header_path",
    "_unified_line_paths",
    "_unified_patch_paths",
    "check_hook_payload",
    "extract_path",
    "extract_paths",
]


_PATH_KEYS: Final[tuple[str, ...]] = (
    "file_path",
    "filePath",
    "path",
    "notebook_path",
    "notebookPath",
    "target_file",
)
_PATCH_KEYS: Final[tuple[str, ...]] = ("patchText", "patch", "diff")
_ARG_CONTAINERS: Final[tuple[str, ...]] = ("tool_input", "args", "arguments")


def _mapping_from_payload(payload: dict[str, object]) -> dict[str, object]:
    for key in _ARG_CONTAINERS:
        value = payload.get(key)
        if isinstance(value, dict):
            return cast(dict[str, object], value)
    output = payload.get("output")
    if isinstance(output, dict):
        args = cast(dict[str, object], output).get("args")
        if isinstance(args, dict):
            return cast(dict[str, object], args)
    return {}


def _path_value(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise IntentValidationError("invalid path value")
    return value


_CODEX_DIRECTIVES = (
    "*** Add File: ",
    "*** Update File: ",
    "*** Delete File: ",
    "*** Move to: ",
)


def _require_codex_bounds(meaningful: list[str]) -> None:
    if (
        not meaningful
        or meaningful[0].strip() != "*** Begin Patch"
        or meaningful[-1].strip() != "*** End Patch"
    ):
        raise IntentValidationError("malformed codex patch boundaries")


def _codex_directive_path(line: str) -> str | None:
    for prefix in _CODEX_DIRECTIVES:
        if line.startswith(prefix):
            return _path_value(line[len(prefix) :])
    if line.startswith("*** "):
        raise IntentValidationError("unsupported patch directive")
    return None


def _validate_codex_headers(meaningful: list[str]) -> None:
    _require_codex_bounds(meaningful)
    if any(line.startswith(("diff --git ", "--- ", "+++ ")) for line in meaningful):
        raise IntentValidationError("ambiguous patch: unified header inside codex patch")


def _codex_patch_paths(lines: list[str]) -> tuple[str, ...]:
    meaningful = [line for line in lines if line.strip()]
    _validate_codex_headers(meaningful)
    paths: list[str] = []
    for line in meaningful:
        if line.strip() in {"*** Begin Patch", "*** End Patch"}:
            continue
        if line.startswith("*** End of File"):
            continue
        path = _codex_directive_path(line)
        if path is not None:
            paths.append(path)
            continue
        if line.startswith(("@@", "+", "-", " ")):
            continue
        raise IntentValidationError("malformed codex patch line")
    if not paths:
        raise IntentValidationError("patch contains no target paths")
    return tuple(dict.fromkeys(paths))


def _unified_header_path(value: str) -> str | None:
    stripped = value.split("\t", 1)[0].strip()
    if stripped == "/dev/null":
        return None
    return stripped[2:] if stripped[:2] in {"a/", "b/"} else stripped


def _diff_git_paths(line: str) -> list[str]:
    rest = line[len("diff --git ") :]
    if '"' in rest:
        raise IntentValidationError("quoted patch paths are not auditable")
    parts = rest.split()
    if len(parts) != 2 or not all(parts):
        raise IntentValidationError("malformed diff --git header")
    paths = [_unified_header_path(part) for part in parts]
    if any(path is None for path in paths):
        raise IntentValidationError("malformed diff --git header")
    return [cast(str, path) for path in paths]


def _unified_line_paths(line: str) -> list[str]:
    if line.startswith("diff --git "):
        return _diff_git_paths(line)
    paths: list[str] = []
    for prefix in ("rename from ", "rename to ", "copy from ", "copy to "):
        if line.startswith(prefix):
            paths.append(_path_value(line[len(prefix) :]))
    for prefix in ("--- ", "+++ "):
        if line.startswith(prefix):
            path = _unified_header_path(line[len(prefix) :])
            if path:
                paths.append(path)
    return paths


def _validate_unified_headers(lines: list[str], text: str) -> None:
    if "GIT binary patch" in text or "Binary files " in text:
        raise IntentValidationError("binary patch is not auditable")
    if any(line.startswith("*** ") for line in lines):
        raise IntentValidationError("ambiguous patch: codex directive inside unified patch")
    header_prefixes = (
        "--- ",
        "+++ ",
        "diff --git ",
        "rename from ",
        "rename to ",
        "copy from ",
        "copy to ",
    )
    if any('"' in line for line in lines if line.startswith(header_prefixes)):
        raise IntentValidationError("quoted patch paths are not auditable")


def _unified_patch_paths(lines: list[str], text: str) -> tuple[str, ...]:
    _validate_unified_headers(lines, text)
    paths = [path for line in lines for path in _unified_line_paths(line)]
    if not paths:
        raise IntentValidationError("patch contains no target paths")
    return tuple(dict.fromkeys(paths))


def _patch_paths(text: object) -> tuple[str, ...]:
    if not isinstance(text, str) or not text.strip():
        raise IntentValidationError("invalid patch payload")
    lines = text.splitlines()
    first = next((line.strip() for line in lines if line.strip()), "")
    if first == "*** Begin Patch":
        return _codex_patch_paths(lines)
    return _unified_patch_paths(lines, text)


def _path_values(mapping: dict[str, object]) -> list[str]:
    return [_path_value(mapping[key]) for key in _PATH_KEYS if key in mapping]


def _edits_paths(mapping: dict[str, object]) -> list[str]:
    edits = mapping.get("edits")
    if not isinstance(edits, list):
        return []
    paths: list[str] = []
    for item in cast(list[object], edits):
        if isinstance(item, dict):
            paths.extend(_path_values(cast(dict[str, object], item)))
    return paths


def _patch_values(mapping: dict[str, object]) -> list[str]:
    paths: list[str] = []
    for key in _PATCH_KEYS:
        if key in mapping:
            paths.extend(_patch_paths(mapping[key]))
    return paths


def extract_paths(payload: dict[str, object]) -> tuple[str, ...]:
    """Extract every path a hook edit can touch, including patch contents."""
    mapping = _mapping_from_payload(payload)
    paths = _path_values(mapping)
    paths.extend(_edits_paths(mapping))
    paths.extend(_patch_values(mapping))
    return tuple(dict.fromkeys(paths))


def extract_path(payload: dict[str, object]) -> str | None:
    """Legacy single-path wrapper; refuses ambiguous multi-path payloads."""
    paths = extract_paths(payload)
    return paths[0] if len(paths) == 1 else None


def _hook_tool(payload: dict[str, object]) -> str | None:
    tool = payload.get("tool_name") or payload.get("tool")
    if isinstance(tool, str) and tool:
        return tool
    input_data = payload.get("input")
    if isinstance(input_data, dict):
        nested = cast(dict[str, object], input_data).get("tool")
        if isinstance(nested, str) and nested:
            return nested
    return None


def _executable_name(raw: str, repo: Path) -> str | None:
    if ":" in raw and "/" not in raw and "\\" not in raw:
        return None
    if "/" not in raw and "\\" not in raw:
        return Path(raw).name.lower().removesuffix(".exe")
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = repo / candidate
    try:
        root = repo.resolve()
        # Keep the symlink path: a POSIX venv python points outside the repo,
        # but the command is still the venv's python (`.venv/bin/python`).
        resolved = Path(os.path.normpath(os.path.abspath(candidate)))
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    if resolved.parent not in {root / ".venv" / "Scripts", root / ".venv" / "bin"}:
        return None
    if not resolved.is_file():
        return None
    return resolved.name.lower().removesuffix(".exe")


_TOOL_CHECKS: dict[str, Callable[[list[str], Path], bool]] = {
    "ruff": _is_safe_ruff_command,
    "pytest": _is_safe_pytest_command,
    "pyright": _is_safe_pyright_command,
    "lizard": _is_safe_lizard_command,
    "vulture": _is_safe_vulture_command,
    "complexipy": _is_safe_complexipy_command,
    "gitleaks": _is_safe_gitleaks_command,
    "pylint": _is_safe_pylint_command,
    "diff-cover": _is_safe_diff_cover_command,
    "lint-imports": lambda args, _repo: _is_safe_importlinter_command(args),
}


def _is_safe_shell_argv(argv: list[str], repo: Path) -> bool:
    if not argv or "=" in argv[0]:
        return False
    exe = _executable_name(argv[0], repo)
    if exe is None:
        return False
    if exe == "c5t":
        return _is_safe_c5t_command(argv, repo)
    if exe == "git":
        return _is_safe_git_command(argv, repo)
    if exe in {"python", "python3"}:
        return _is_safe_python_command(argv, repo)
    checker = _TOOL_CHECKS.get(exe)
    return checker(argv[1:], repo) if checker is not None else False


def _shell_argv(raw: str) -> tuple[list[str] | None, str]:
    if any(token in raw for token in _SHELL_FORBIDDEN):
        return None, "shell command contains forbidden metacharacters"
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):
        return None, "shell command contains control characters"
    try:
        argv = list(shlex.split(raw, posix=True))
    except ValueError:
        return None, "shell command could not be parsed"
    if not argv or any(not part for part in argv):
        return None, "shell command contains an empty argument"
    return argv, ""


def _is_repo_cwd(value: str, repo: Path) -> bool:
    path = Path(value)
    if not path.is_absolute():
        return False
    try:
        return path.resolve() == repo.resolve()
    except OSError:
        return False


def _payload_cwd_values(payload: dict[str, object]) -> list[object]:
    mapping = _mapping_from_payload(payload)
    values: list[object] = []
    for source in (payload, mapping):
        for key in ("cwd", "workdir", "working_directory"):
            if key in source:
                values.append(source[key])
    return values


def _check_payload_cwd(payload: dict[str, object], tool: str, repo: Path) -> CheckResult | None:
    for cwd in _payload_cwd_values(payload):
        if cwd is None:
            continue
        if not isinstance(cwd, str) or not _is_repo_cwd(cwd, repo):
            return CheckResult(False, f"{tool!r} payload cwd outside repo", None, "")
    return None


def _check_shell_payload(payload: dict[str, object], tool: str, repo: Path) -> CheckResult:
    mapping = _mapping_from_payload(payload)
    raw = mapping.get("command") or mapping.get("cmd")
    if not isinstance(raw, str) or not raw.strip():
        return CheckResult(False, f"shell tool {tool!r} payload without command", None, "")
    cwd_error = _check_payload_cwd(payload, tool, repo)
    if cwd_error is not None:
        return cwd_error
    argv, error = _shell_argv(raw)
    if argv is None:
        return CheckResult(False, error, None, "")
    if _is_safe_shell_argv(argv, repo):
        return CheckResult(True, f"allowed shell command: {argv[0]}", None, "")
    return CheckResult(False, f"shell command not allowed: {argv[0] if argv else ''}", None, "")


def _host_tool_sets(
    host: str | None,
) -> tuple[frozenset[str], frozenset[str], frozenset[str]] | None:
    if host is None:
        return READ_TOOLS, EDIT_TOOLS, SHELL_TOOLS
    if host not in HOOK_HOSTS:
        return None
    return READ_ONLY_TOOLS_BY_HOST[host], EDIT_TOOLS_BY_HOST[host], SHELL_TOOLS_BY_HOST[host]


def _check_hook_paths(
    conn: sqlite3.Connection,
    paths: tuple[str, ...],
    repo: Path,
    branch: str | None,
) -> CheckResult:
    if not paths:
        return CheckResult(False, "hook payload without paths", None, "")
    result: CheckResult | None = None
    for path in paths:
        result = check_path(conn, path, repo=repo, branch=branch)
        if not result.allowed:
            return result
    return CheckResult(
        True,
        f"{len(paths)} path(s) in scope",
        result.intent_id if result else None,
        paths[0],
    )


def check_hook_payload(
    conn: sqlite3.Connection,
    payload: dict[str, object],
    *,
    repo: Path,
    branch: str | None = None,
    host: str | None = None,
) -> CheckResult:
    tool_sets = _host_tool_sets(host)
    if tool_sets is None:
        return CheckResult(False, f"unknown hook host: {host!r}", None, "")
    read_tools, edit_tools, shell_tools = tool_sets
    tool = _hook_tool(payload)
    if tool is None:
        return CheckResult(False, "missing or invalid tool", None, "")
    if tool in read_tools:
        return CheckResult(True, f"read-only tool: {tool}", None, "")
    if tool in shell_tools:
        return _check_shell_payload(payload, tool, repo)
    if tool not in edit_tools:
        return CheckResult(False, f"unknown tool: {tool!r}", None, "")
    cwd_error = _check_payload_cwd(payload, tool, repo)
    if cwd_error is not None:
        return cwd_error
    try:
        paths = extract_paths(payload)
    except IntentValidationError as exc:
        return CheckResult(False, str(exc), None, "")
    if not paths:
        return CheckResult(False, f"edit tool {tool!r} payload without valid path", None, "")
    return _check_hook_paths(conn, paths, repo, branch)
