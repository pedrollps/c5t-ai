"""Packages and the pytest probe of base and current trees.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import json
import os
import shutil
import tempfile
import tomllib
import uuid
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from .intent_model import (
    _RUNNER,
    ConfigError,
    PackagePlan,
)
from .intent_paths import (
    _git,
)

__all__ = [
    "_base_envelope_problem",
    "_base_problem",
    "_base_records_problem",
    "_base_result_problem",
    "_c5t_table",
    "_current_envelope_problem",
    "_current_missing_problem",
    "_current_problem",
    "_current_result_problem",
    "_package_plan",
    "_packages_from_text",
    "_probe_env",
    "_probe_failed_records",
    "_probe_passed",
    "_read_packages",
    "_read_worktree_packages",
    "_run_probe",
    "_validate_packages",
]


def _c5t_table(text: str) -> dict[str, object] | None:
    try:
        data = cast(dict[str, object], tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError("config_invalid", f"pyproject.toml is not valid TOML: {exc}") from exc
    tool = data.get("tool")
    if tool is None:
        return None
    if not isinstance(tool, dict):
        raise ConfigError("config_invalid", "pyproject.toml has invalid [tool]")
    c5t = cast(dict[str, object], tool).get("c5t")
    if c5t is None:
        return None
    if not isinstance(c5t, dict):
        raise ConfigError("config_invalid", "pyproject.toml has invalid [tool.c5t]")
    return cast(dict[str, object], c5t)


def _validate_packages(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ConfigError(
            "packages_invalid",
            "[tool.c5t].packages must be a non-empty list of names",
        )
    values: list[str] = []
    for item in cast(list[object], value):
        if not isinstance(item, str) or not item.strip() or "." in item:
            raise ConfigError(
                "packages_invalid",
                "[tool.c5t].packages must be a non-empty list of top-level names",
            )
        values.append(item.strip())
    if not values:
        raise ConfigError("packages_invalid", "[tool.c5t].packages must not be empty")
    return tuple(values)


def _packages_from_text(text: str, *, allow_missing: bool) -> tuple[str, ...] | None:
    table = _c5t_table(text)
    if table is None:
        if allow_missing:
            return None
        raise ConfigError("config_invalid", "pyproject.toml is missing [tool.c5t]")
    return _validate_packages(table.get("packages"))


def _read_packages(repo: Path, ref: str, *, allow_missing: bool) -> tuple[str, ...] | None:
    result = _git(repo, "show", f"{ref}:pyproject.toml")
    if result.returncode != 0:
        if allow_missing:
            return None
        raise ConfigError("pyproject_missing", f"pyproject.toml missing at {ref}")
    return _packages_from_text(result.stdout, allow_missing=False)


def _read_worktree_packages(repo: Path) -> tuple[str, ...]:
    path = repo / "pyproject.toml"
    if not path.is_file():
        raise ConfigError("pyproject_missing", "pyproject.toml missing in worktree")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError("config_invalid", f"cannot read pyproject.toml: {exc}") from exc
    packages = _packages_from_text(text, allow_missing=False)
    if packages is None:
        raise ConfigError("config_invalid", "pyproject.toml has no [tool.c5t].packages")
    return packages


def _package_plan(repo: Path, base: str, *, current_root: Path | None = None) -> PackagePlan:
    current = _read_worktree_packages(current_root or repo)
    base_packages = _read_packages(repo, base, allow_missing=True)
    bootstrap = base_packages is None
    effective_base = current if base_packages is None else base_packages
    if not set(current).issuperset(effective_base):
        removed = ", ".join(sorted(set(effective_base) - set(current)))
        return PackagePlan(
            current,
            effective_base,
            bootstrap,
            "anti_downgrade",
            f"HEAD removed packages: {removed}",
        )
    return PackagePlan(current, effective_base, bootstrap)


@contextmanager
def _probe_env(
    plugin_dir: Path,
    report_path: Path,
    package_root: Path,
    packages: Sequence[str],
    *,
    plugin_module: str,
) -> Generator[None, None, None]:
    old_addopts = os.environ.get("PYTEST_ADDOPTS")
    old_pythonpath = os.environ.get("PYTHONPATH")
    old_report = os.environ.get("C5T_PROBE_JSON")
    old_packages = os.environ.get("C5T_PROBE_PACKAGES")
    os.environ["PYTEST_ADDOPTS"] = f"-p {plugin_module} -p no:xdist {old_addopts or ''}".strip()
    path_parts = [plugin_dir.as_posix(), package_root.as_posix()]
    if old_pythonpath:
        path_parts.append(old_pythonpath)
    os.environ["PYTHONPATH"] = os.pathsep.join(path_parts)
    os.environ["C5T_PROBE_JSON"] = str(report_path)
    os.environ["C5T_PROBE_PACKAGES"] = json.dumps(list(packages))
    try:
        yield
    finally:
        if old_addopts is None:
            os.environ.pop("PYTEST_ADDOPTS", None)
        else:
            os.environ["PYTEST_ADDOPTS"] = old_addopts
        if old_pythonpath is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = old_pythonpath
        if old_report is None:
            os.environ.pop("C5T_PROBE_JSON", None)
        else:
            os.environ["C5T_PROBE_JSON"] = old_report
        if old_packages is None:
            os.environ.pop("C5T_PROBE_PACKAGES", None)
        else:
            os.environ["C5T_PROBE_PACKAGES"] = old_packages


def _run_probe(
    tests: Sequence[str],
    cwd: Path,
    runner: _RUNNER,
    packages: Sequence[str],
    *,
    plugin_source: Path | None = None,
) -> list[tuple[int, dict[str, object] | None]]:
    source = plugin_source or Path(__file__).with_name("pytest_probe.py")
    with tempfile.TemporaryDirectory(prefix="c5t-probe-", ignore_cleanup_errors=True) as raw:
        plugin_dir = Path(raw)
        plugin_module = f"_c5t_pytest_probe_{uuid.uuid4().hex}"
        shutil.copy2(source, plugin_dir / f"{plugin_module}.py")
        results: list[tuple[int, dict[str, object] | None]] = []
        for index, command in enumerate(tests):
            report_path = plugin_dir / f"probe-{index}.json"
            with _probe_env(
                plugin_dir,
                report_path,
                cwd,
                packages,
                plugin_module=plugin_module,
            ):
                completed = runner(command, cwd)
            payload: dict[str, object] | None = None
            if report_path.is_file():
                parsed = json.loads(report_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    payload = cast(dict[str, object], parsed)
            results.append((completed.returncode, payload))
    return results


def _probe_failed_records(payload: dict[str, object]) -> list[tuple[str, str, str]]:
    raw_tests = payload.get("tests")
    if not isinstance(raw_tests, list):
        return []
    records: list[tuple[str, str, str]] = []
    for raw in cast(list[object], raw_tests):
        if not isinstance(raw, dict):
            continue
        item = cast(dict[str, object], raw)
        records.append(
            (
                str(item.get("nodeid", "")),
                str(item.get("when", "")),
                str(item.get("type", "")),
            )
        )
    return records


def _probe_passed(payload: dict[str, object]) -> set[str]:
    raw_passed = payload.get("passed")
    if not isinstance(raw_passed, list):
        return set()
    return {str(item) for item in cast(list[object], raw_passed)}


def _base_envelope_problem(rc: int, payload: dict[str, object] | None) -> str:
    if rc == 0:
        return "red test passed before the change; red->green not proven"
    if rc != 1:
        return f"base test did not fail cleanly (rc={rc}); red->green not proven"
    if payload is None:
        return "base test did not fail cleanly (probe missing); red->green not proven"
    if payload.get("exitstatus") != rc:
        return "base probe exitstatus does not match rc; red->green not proven"
    collect_errors = payload.get("collect_errors")
    if isinstance(collect_errors, list) and collect_errors:
        return "base test did not fail cleanly (collection error); red->green not proven"
    return ""


def _base_records_problem(payload: dict[str, object]) -> tuple[str, list[str]]:
    records = _probe_failed_records(payload)
    call_records = [record for record in records if record[1] == "call"]
    if not call_records:
        return "base test did not fail cleanly (no call failure); red->green not proven", []
    if any(record[1] != "call" for record in records):
        return "base test did not fail cleanly (setup/teardown failure); red->green not proven", []
    if any(
        record[2] in {"ImportError", "ModuleNotFoundError", "NameError", "SyntaxError"}
        for record in call_records
    ):
        return "base test did not fail cleanly (import/name error); red->green not proven", []
    return "", [record[0] for record in call_records]


def _base_result_problem(
    rc: int,
    payload: dict[str, object] | None,
) -> tuple[str, list[str]]:
    problem = _base_envelope_problem(rc, payload)
    if problem:
        return problem, []
    return _base_records_problem(cast(dict[str, object], payload))


def _base_problem(results: Sequence[tuple[int, dict[str, object] | None]]) -> tuple[str, list[str]]:
    if not results:
        return "no tests executed; red->green not proven", []
    failed_nodeids: list[str] = []
    for rc, payload in results:
        problem, nodeids = _base_result_problem(rc, payload)
        if problem:
            return problem, []
        failed_nodeids.extend(nodeids)
    return "", failed_nodeids


def _current_envelope_problem(rc: int, payload: dict[str, object] | None) -> str:
    if rc != 0:
        return "test still fails after the change"
    if payload is None:
        return "current test did not produce a probe report"
    if payload.get("exitstatus") != rc:
        return "current probe exitstatus does not match rc"
    collect_errors = payload.get("collect_errors")
    if isinstance(collect_errors, list) and collect_errors:
        return "current test has collection errors"
    raw_tests = payload.get("tests")
    if isinstance(raw_tests, list) and raw_tests:
        return "current test reported failures but exited zero"
    return ""


def _current_missing_problem(
    payload: dict[str, object],
    expected_nodeids: Sequence[str],
) -> str:
    passed = _probe_passed(payload)
    if not passed:
        return "current test has no passed nodeid"
    missing = [nodeid for nodeid in expected_nodeids if nodeid not in passed]
    if missing:
        return f"current test did not pass base failure: {', '.join(missing)}"
    return ""


def _current_result_problem(
    rc: int,
    payload: dict[str, object] | None,
    expected_nodeids: Sequence[str],
) -> str:
    problem = _current_envelope_problem(rc, payload)
    if problem:
        return problem
    return _current_missing_problem(cast(dict[str, object], payload), expected_nodeids)


def _current_problem(
    results: Sequence[tuple[int, dict[str, object] | None]],
    expected_nodeids: Sequence[str],
) -> str:
    if not results:
        return "no tests executed after the change"
    for rc, payload in results:
        problem = _current_result_problem(rc, payload, expected_nodeids)
        if problem:
            return problem
    return ""
