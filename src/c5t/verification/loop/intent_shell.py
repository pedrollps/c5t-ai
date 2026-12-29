"""Which shell commands the hook lets through.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Final

from .intent_model import (
    KINDS,
    RISKS,
)

__all__ = [
    "_COMMIT_BOOL_FLAGS",
    "_COMMIT_VALUE_FLAGS",
    "_COMPLEXIPY_VALUE_FLAGS",
    "_DIFF_COVER_VALUE_FLAGS",
    "_GITLEAKS_BOOL_FLAGS",
    "_GITLEAKS_VALUE_FLAGS",
    "_GIT_ADD_BOOL_FLAGS",
    "_GIT_BRANCH_READ_FLAGS",
    "_GIT_READ_FORBIDDEN",
    "_GIT_READ_SUBCOMMANDS",
    "_INTENT_ALLOWED",
    "_LIZARD_BOOL_FLAGS",
    "_PYLINT_VALUE_FLAGS",
    "_PYTEST_BOOL_FLAGS",
    "_PYTEST_DIST",
    "_PYTEST_TB",
    "_PYTEST_VALUE_FLAGS",
    "_RUFF_CHECK_BOOL_FLAGS",
    "_RUFF_CHECK_VALUE_FLAGS",
    "_RUFF_FORMAT_BOOL_FLAGS",
    "_SHELL_FORBIDDEN",
    "_VULTURE_VALUE_FLAGS",
    "_check_flags",
    "_check_one_flag",
    "_commit_short_step",
    "_commit_step",
    "_commit_value_step",
    "_flag_value",
    "_is_git_path",
    "_is_int_value",
    "_is_module_name",
    "_is_percent_value",
    "_is_pytest_path",
    "_is_ref_value",
    "_is_repo_path",
    "_is_report_value",
    "_is_safe_c5t_command",
    "_is_safe_commit_args",
    "_is_safe_complexipy_command",
    "_is_safe_diff_cover_command",
    "_is_safe_git_command",
    "_is_safe_gitleaks_command",
    "_is_safe_importlinter_command",
    "_is_safe_intent_command",
    "_is_safe_lizard_command",
    "_is_safe_pylint_command",
    "_is_safe_pyright_command",
    "_is_safe_pytest_command",
    "_is_safe_python_command",
    "_is_safe_ruff_command",
    "_is_safe_value",
    "_is_safe_vulture_command",
    "_is_select_value",
    "_is_temp_or_repo_path",
    "_is_temp_path",
    "_is_test_expression",
    "_option_forbidden",
]


_SHELL_FORBIDDEN: Final[tuple[str, ...]] = (
    "\n",
    "\r",
    "\x00",
    ";",
    "|",
    "&",
    ">",
    "<",
    "`",
    "$",
    "{",
    "}",
    "*",
    "?",
    "[",
    "]",
    "%",
    "^",
    "!",
    "~",
    "(",
    ")",
    "#",
    "'",
    "\\",
)
_GIT_READ_SUBCOMMANDS: Final[frozenset[str]] = frozenset(
    {
        "status",
        "diff",
        "log",
        "show",
        "rev-parse",
        "ls-files",
        "describe",
        "rev-list",
    }
)
_GIT_READ_FORBIDDEN: Final[tuple[str, ...]] = ("--output", "--ext-diff", "--no-index")
_GIT_BRANCH_READ_FLAGS: Final[frozenset[str]] = frozenset(
    {"--show-current", "--list", "-l", "-a", "--all", "-v", "-vv"}
)
_INTENT_ALLOWED: Final[frozenset[str]] = frozenset({"check", "show", "verify", "note"})
_GIT_ADD_BOOL_FLAGS: Final[frozenset[str]] = frozenset(
    {"-n", "--dry-run", "-v", "--verbose", "-N", "--intent-to-add"}
)
_PYTEST_BOOL_FLAGS: Final[frozenset[str]] = frozenset(
    {"-q", "-v", "-x", "-s", "--no-header", "--no-summary", "--disable-warnings"}
)
_PYTEST_VALUE_FLAGS: Final[frozenset[str]] = frozenset(
    {"-k", "-m", "-n", "--dist", "--tb", "--maxfail", "--durations", "-r", "--cov", "--cov-report"}
)
_PYTEST_DIST: Final[frozenset[str]] = frozenset(
    {"load", "loadgroup", "loadfile", "no", "worksteal"}
)
_PYTEST_TB: Final[frozenset[str]] = frozenset({"short", "line", "native", "auto", "long", "no"})
_RUFF_CHECK_BOOL_FLAGS: Final[frozenset[str]] = frozenset({"--preview", "--no-cache"})
_RUFF_CHECK_VALUE_FLAGS: Final[frozenset[str]] = frozenset({"--select"})
_RUFF_FORMAT_BOOL_FLAGS: Final[frozenset[str]] = frozenset({"--check", "--diff"})
_LIZARD_BOOL_FLAGS: Final[frozenset[str]] = frozenset({"--csv"})
_VULTURE_VALUE_FLAGS: Final[frozenset[str]] = frozenset({"--min-confidence"})
_COMPLEXIPY_VALUE_FLAGS: Final[frozenset[str]] = frozenset({"--output-format", "--output"})
_GITLEAKS_BOOL_FLAGS: Final[frozenset[str]] = frozenset({"--no-banner", "--redact"})
_GITLEAKS_VALUE_FLAGS: Final[frozenset[str]] = frozenset({"--source"})
_PYLINT_VALUE_FLAGS: Final[frozenset[str]] = frozenset(
    {"--disable", "--enable", "--min-similarity-lines"}
)
_DIFF_COVER_VALUE_FLAGS: Final[frozenset[str]] = frozenset({"--compare-branch", "--fail-under"})


def _is_safe_value(value: str) -> bool:
    return bool(value) and not value.startswith("-")


def _is_module_name(value: str) -> bool:
    return (
        _is_safe_value(value)
        and any(char.isalnum() for char in value)
        and all(char.isalnum() or char in "_." for char in value)
    )


def _is_test_expression(value: str) -> bool:
    return _is_safe_value(value) and all(char.isalnum() or char in " _.:+-" for char in value)


def _is_select_value(value: str) -> bool:
    return _is_safe_value(value) and all(char.isalnum() or char in ",_-" for char in value)


def _is_ref_value(value: str) -> bool:
    return _is_safe_value(value) and all(char.isalnum() or char in "._/-" for char in value)


def _is_int_value(value: str) -> bool:
    return value.isdigit()


def _is_percent_value(value: str) -> bool:
    try:
        number = float(value)
    except ValueError:
        return False
    return 0 <= number <= 100


def _is_temp_path(value: str) -> bool:
    if not value:
        return False
    path = Path(value)
    if not path.is_absolute():
        return False
    try:
        relative = path.resolve().relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False
    return any(part.startswith("c5t-") for part in relative.parts)


def _is_report_value(value: str, repo: Path) -> bool:
    kind, sep, path = value.partition(":")
    if kind in {"term", "term-missing"} and not sep:
        return True
    if kind not in {"json", "xml"} or not sep:
        return False
    return _is_temp_path(path)


def _is_repo_path(value: str, repo: Path) -> bool:
    if not value:
        return False
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = repo / candidate
    try:
        candidate.resolve().relative_to(repo.resolve())
    except (OSError, ValueError):
        return False
    return True


def _is_pytest_path(value: str, repo: Path) -> bool:
    return _is_repo_path(value.split("::", 1)[0], repo)


def _is_temp_or_repo_path(value: str, repo: Path) -> bool:
    if not value:
        return False
    if _is_repo_path(value, repo):
        return True
    try:
        Path(value).resolve().relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False
    return True


def _flag_value(
    args: list[str], index: int, value_flags: frozenset[str]
) -> tuple[str | None, int | None]:
    name, separator, inline = args[index].partition("=")
    if name not in value_flags:
        return None, None
    if separator:
        return (inline, 1) if inline else (None, 0)
    if index + 1 >= len(args) or args[index + 1].startswith("-"):
        return None, 0
    return args[index + 1], 2


def _valid_flag_value(validator: Callable[[str], bool] | None, value: str | None) -> bool:
    return validator is None or value is None or validator(value)


def _check_one_flag(
    args: list[str],
    index: int,
    bool_flags: frozenset[str],
    value_flags: frozenset[str],
    positional: Callable[[str], bool] | None,
    validators: dict[str, Callable[[str], bool]] | None,
) -> int | None:
    arg = args[index]
    if arg == "--":
        return None
    if arg in bool_flags:
        return index + 1
    value, step = _flag_value(args, index, value_flags)
    if step == 0:
        return None
    if step is not None:
        validator = validators.get(arg.split("=", 1)[0]) if validators else None
        if not _valid_flag_value(validator, value):
            return None
        return index + step
    if arg.startswith("-"):
        return None
    if positional is None or not positional(arg):
        return None
    return index + 1


def _check_flags(
    args: list[str],
    bool_flags: frozenset[str],
    value_flags: frozenset[str],
    *,
    positional: Callable[[str], bool] | None = None,
    validators: dict[str, Callable[[str], bool]] | None = None,
) -> bool:
    index = 0
    while index < len(args):
        next_index = _check_one_flag(args, index, bool_flags, value_flags, positional, validators)
        if next_index is None:
            return False
        index = next_index
    return True


def _option_forbidden(arg: str, forbidden: frozenset[str] | tuple[str, ...]) -> bool:
    name = arg.split("=", 1)[0]
    return any(name == item or (len(name) >= 3 and item.startswith(name)) for item in forbidden)


_COMMIT_VALUE_FLAGS: Final[frozenset[str]] = frozenset({"-m", "--message"})
_COMMIT_BOOL_FLAGS: Final[frozenset[str]] = frozenset({"-q", "--quiet", "-s", "--signoff"})


def _commit_value_step(args: list[str], index: int) -> tuple[int, bool] | None:
    arg = args[index]
    if arg in _COMMIT_VALUE_FLAGS:
        if index + 1 >= len(args) or not args[index + 1]:
            return None
        return index + 2, True
    if arg.startswith("--message="):
        return (index + 1, True) if arg != "--message=" else None
    return None


def _commit_short_step(args: list[str], index: int) -> tuple[int, bool] | None:
    arg = args[index]
    if not arg.startswith("-") or arg.startswith("--"):
        return None
    letters = arg[1:]
    if not letters or any(letter not in "qsm" for letter in letters):
        return None
    if letters.count("m") == 0:
        return index + 1, False
    if letters.count("m") != 1 or letters[-1] != "m" or index + 1 >= len(args):
        return None
    return index + 2, True


def _commit_step(args: list[str], index: int) -> tuple[int, bool] | None:
    value = _commit_value_step(args, index)
    if value is not None:
        return value
    if args[index] in _COMMIT_BOOL_FLAGS:
        return index + 1, False
    return _commit_short_step(args, index)


def _is_safe_commit_args(args: list[str]) -> bool:
    if not args:
        return False
    has_message = False
    index = 0
    while index < len(args):
        step = _commit_step(args, index)
        if step is None:
            return False
        index, message = step
        has_message = has_message or message
    return has_message


def _is_git_path(value: str, repo: Path) -> bool:
    if ".." in Path(value).parts:
        return False
    if not value or value.startswith(":") or value in {".", "./", "*", ":/"}:
        return False
    if not _is_repo_path(value, repo):
        return False
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = repo / candidate
    try:
        resolved = candidate.resolve()
        root = repo.resolve()
    except OSError:
        return False
    return resolved != root and not resolved.is_dir()


def _is_safe_git_command(argv: list[str], repo: Path) -> bool:
    if len(argv) < 2 or argv[1].startswith("-"):
        return False
    sub = argv[1]
    rest = argv[2:]
    if sub in _GIT_READ_SUBCOMMANDS:
        return not any(_option_forbidden(arg, _GIT_READ_FORBIDDEN) for arg in rest)
    if sub == "branch":
        return all(arg in _GIT_BRANCH_READ_FLAGS for arg in rest)
    if sub == "add":
        if not rest:
            return False
        return _check_flags(
            rest,
            _GIT_ADD_BOOL_FLAGS,
            frozenset(),
            positional=lambda value: _is_git_path(value, repo),
        )
    if sub == "commit":
        return _is_safe_commit_args(rest)
    return False


def _is_safe_ruff_command(args: list[str], repo: Path) -> bool:
    if not args:
        return False
    if args[0] == "check":
        return _check_flags(
            args[1:],
            _RUFF_CHECK_BOOL_FLAGS,
            _RUFF_CHECK_VALUE_FLAGS,
            positional=lambda value: _is_repo_path(value, repo),
            validators={"--select": _is_select_value},
        )
    if args[0] == "format":
        if not any(arg in _RUFF_FORMAT_BOOL_FLAGS for arg in args[1:]):
            return False
        return _check_flags(
            args[1:],
            _RUFF_FORMAT_BOOL_FLAGS,
            frozenset(),
            positional=lambda value: _is_repo_path(value, repo),
        )
    return False


def _new_intent_flags(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args[1:],
        frozenset({"--json"}),
        frozenset(
            {
                "--kind",
                "--title",
                "--scope",
                "--test",
                "--hypothesis",
                "--evidence",
                "--risk",
                "--metric-name",
                "--metric-unit",
                "--baseline",
                "--target",
                "--comparator",
                "--method",
                "--repo",
            }
        ),
        validators={
            "--kind": lambda value: value in KINDS,
            "--risk": lambda value: value in RISKS,
            "--scope": lambda value: _is_repo_path(value, repo),
            "--repo": lambda value: _is_repo_path(value, repo),
        },
    )


def _is_safe_intent_command(args: list[str], repo: Path) -> bool:
    if not args:
        return False
    sub = args[0]
    if sub == "new":
        return _new_intent_flags(args, repo)
    if sub == "check":
        return _check_flags(
            args[1:],
            frozenset({"--staged", "--json"}),
            frozenset({"--path", "--repo"}),
            validators={
                "--path": lambda value: _is_repo_path(value, repo),
                "--repo": lambda value: _is_repo_path(value, repo),
            },
        )
    if sub == "verify":
        return _check_flags(
            args[1:],
            frozenset({"--json"}),
            frozenset({"--id", "--base", "--repo"}),
            validators={
                "--base": _is_ref_value,
                "--repo": lambda value: _is_repo_path(value, repo),
            },
        )
    if sub == "show":
        return _check_flags(args[1:], frozenset({"--json"}), frozenset({"--id"}))
    if sub == "note":
        return _check_flags(
            args[1:],
            frozenset({"--json"}),
            frozenset({"--id", "--text"}),
        )
    return False


def _allowed_intent_subcommand(argv: list[str]) -> bool:
    return len(argv) >= 3 and argv[2] in _INTENT_ALLOWED


def _is_safe_c5t_command(argv: list[str], repo: Path) -> bool:
    if len(argv) < 2:
        return False
    if argv[1] == "intent":
        if not _allowed_intent_subcommand(argv):
            return False
        return _is_safe_intent_command(argv[2:], repo)
    if argv[1] == "gate":
        return _check_flags(
            argv[2:],
            frozenset({"--no-tests"}),
            frozenset({"--profile", "--repo"}),
            validators={
                "--profile": _is_safe_value,
                "--repo": lambda value: _is_repo_path(value, repo),
            },
        )
    if argv[1] == "doctor":
        return _check_flags(
            argv[2:],
            frozenset({"--json"}),
            frozenset({"--repo"}),
            validators={"--repo": lambda value: _is_repo_path(value, repo)},
        )
    if argv[1] == "merge-check":
        return _check_flags(
            argv[2:],
            frozenset({"--json"}),
            frozenset({"--base", "--legacy-before", "--repo"}),
            validators={
                "--base": _is_ref_value,
                "--legacy-before": _is_ref_value,
                "--repo": lambda value: _is_repo_path(value, repo),
            },
        )
    if len(argv) >= 3 and argv[1] == "db" and argv[2] == "status":
        return _check_flags(argv[3:], frozenset({"--json"}), frozenset())
    return False


def _is_safe_pytest_command(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args,
        _PYTEST_BOOL_FLAGS,
        _PYTEST_VALUE_FLAGS,
        positional=lambda value: _is_pytest_path(value, repo),
        validators={
            "-k": _is_test_expression,
            "-m": _is_test_expression,
            "-n": lambda value: value.isdigit() or value == "auto",
            "--dist": lambda value: value in _PYTEST_DIST,
            "--tb": lambda value: value in _PYTEST_TB,
            "--maxfail": _is_int_value,
            "--durations": _is_int_value,
            "-r": lambda value: value.isalpha(),
            "--cov": lambda value: value == "src/c5t" or _is_module_name(value),
            "--cov-report": lambda value: _is_report_value(value, repo),
        },
    )


def _is_safe_pyright_command(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args,
        frozenset({"--help"}),
        frozenset(),
        positional=lambda value: _is_repo_path(value, repo),
    )


def _is_safe_importlinter_command(args: list[str]) -> bool:
    return not args or args == ["--help"]


def _is_safe_python_command(argv: list[str], repo: Path) -> bool:
    if len(argv) < 3 or argv[1] != "-m":
        return False
    mod = argv[2]
    if mod == "ruff":
        return _is_safe_ruff_command(argv[3:], repo)
    if mod == "pytest":
        return _is_safe_pytest_command(argv[3:], repo)
    if mod == "pyright":
        return _is_safe_pyright_command(argv[3:], repo)
    if mod == "c5t":
        return _is_safe_c5t_command(["c5t", *argv[3:]], repo)
    if mod == "importlinter":
        return _is_safe_importlinter_command(argv[3:])
    return False


def _is_safe_lizard_command(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args,
        _LIZARD_BOOL_FLAGS,
        frozenset(),
        positional=lambda value: _is_repo_path(value, repo),
    )


def _is_safe_vulture_command(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args,
        frozenset(),
        _VULTURE_VALUE_FLAGS,
        positional=lambda value: _is_repo_path(value, repo),
        validators={"--min-confidence": _is_percent_value},
    )


def _is_safe_complexipy_command(args: list[str], repo: Path) -> bool:
    has_format = any(arg == "--output-format" or arg.startswith("--output-format=") for arg in args)
    has_output = any(arg == "--output" or arg.startswith("--output=") for arg in args)
    if has_format != has_output:
        return False
    return _check_flags(
        args,
        frozenset(),
        _COMPLEXIPY_VALUE_FLAGS,
        positional=lambda value: _is_repo_path(value, repo),
        validators={
            "--output-format": lambda value: value == "json",
            "--output": _is_temp_path,
        },
    )


def _is_safe_gitleaks_command(args: list[str], repo: Path) -> bool:
    if not args or args[0] != "detect":
        return False
    return _check_flags(
        args[1:],
        _GITLEAKS_BOOL_FLAGS,
        _GITLEAKS_VALUE_FLAGS,
        validators={"--source": lambda value: _is_repo_path(value, repo)},
    )


def _is_safe_pylint_command(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args,
        frozenset(),
        _PYLINT_VALUE_FLAGS,
        positional=lambda value: _is_repo_path(value, repo),
        validators={
            "--disable": lambda value: _is_select_value(value) or value == "all",
            "--enable": lambda value: _is_select_value(value) or value == "all",
            "--min-similarity-lines": _is_int_value,
        },
    )


def _is_safe_diff_cover_command(args: list[str], repo: Path) -> bool:
    return _check_flags(
        args,
        frozenset(),
        _DIFF_COVER_VALUE_FLAGS,
        positional=lambda value: _is_temp_or_repo_path(value, repo),
        validators={
            "--compare-branch": _is_ref_value,
            "--fail-under": _is_percent_value,
        },
    )
