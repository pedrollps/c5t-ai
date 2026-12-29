"""Pytest plugin that records machine-readable outcomes for C5T verify."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, cast

_STATE: dict[str, list[Any]] = {"tests": [], "collect_errors": [], "passed": []}


def _c5t_origin() -> str:
    try:
        import c5t.verification.loop as c5t
    except ImportError:
        return ""
    return str(Path(c5t.__file__).resolve())


def _module_record(module: Any) -> dict[str, object]:
    file = getattr(module, "__file__", None)
    if isinstance(file, str):
        return {"file": os.path.abspath(file), "path": []}
    paths = getattr(module, "__path__", None)
    if paths is None or isinstance(paths, (str, bytes)):
        return {"file": None, "path": []}
    try:
        entries = [os.path.abspath(str(path)) for path in list(paths)]
    except TypeError:
        entries = []
    return {"file": None, "path": entries}


def _declared_names() -> frozenset[str]:
    raw = os.environ.get("C5T_PROBE_PACKAGES", "[]")
    try:
        names = json.loads(raw)
    except json.JSONDecodeError:
        return frozenset()
    if not isinstance(names, list):
        return frozenset()
    return frozenset(name for name in cast(list[object], names) if isinstance(name, str) and name)


def _prefixed_modules(names: frozenset[str]) -> dict[str, dict[str, object]]:
    origins: dict[str, dict[str, object]] = {}
    for key, module in list(cast(dict[str, ModuleType | None], sys.modules).items()):
        if module is None:
            continue
        if key.split(".")[0] in names:
            origins[key] = _module_record(module)
    return origins


def _package_origins() -> dict[str, dict[str, object]]:
    return _prefixed_modules(_declared_names())


def pytest_configure(config: Any) -> None:
    _STATE["tests"] = []
    _STATE["collect_errors"] = []
    _STATE["passed"] = []


def pytest_collectreport(report: Any) -> None:
    if report.failed:
        _STATE["collect_errors"].append(
            {
                "nodeid": report.nodeid,
                "when": "collect",
                "outcome": report.outcome,
                "type": "CollectError",
            }
        )


def pytest_exception_interact(node: Any, call: Any, report: Any) -> None:
    excinfo = call.excinfo
    if excinfo is None:
        return
    _STATE["tests"].append(
        {
            "nodeid": report.nodeid,
            "when": call.when,
            "outcome": report.outcome,
            "type": excinfo.typename,
        }
    )


def pytest_runtest_logreport(report: Any) -> None:
    if report.when == "call" and report.passed:
        _STATE["passed"].append(report.nodeid)


def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    raw = os.environ.get("C5T_PROBE_JSON")
    if not raw:
        return
    target = Path(raw)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "exitstatus": int(exitstatus),
        "tests": _STATE["tests"],
        "collect_errors": _STATE["collect_errors"],
        "passed": _STATE["passed"],
        "c5t_file": _c5t_origin(),
        "origins": _package_origins(),
    }
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
