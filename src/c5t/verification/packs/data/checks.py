"""Checks the judge calls: each takes the JSON input and returns a CheckResult.

Rules followed (plan section 2, rule 17, and stage 12):
- a check result is evidence; PASS only when it matches something locked:
  the criteria file for ``data.schema`` and ``data.limits``, the data files for
  ``data.hash``, and both criteria and measured data for ``data.residual``;
- a locked file whose hash changed: FAIL (the data or the criteria were altered);
- nothing locked: INDETERMINATE at best (FAIL is still FAIL);
- a missing library is SKIPPED when the input says optional, otherwise FAIL.

Input (paths are relative to ``base_dir``, itself relative to the input file's
folder, which is also the default)::

    {"data": {"format": "can", "log": "motor.log", "dbc": "motor.dbc"},
     "criteria": "criteria.toml",
     "locks": {"motor.log": "sha256:...", "motor.dbc": "sha256:...",
               "criteria.toml": "sha256:..."},
     "model": {"kind": "dcm_step", "params": {...}},      # data.residual only
     "structure": {"inputs": ["current"], "noise_window_s": [0, 0.05]},  # optional, residual
     "optional": false}

With "structure", data.residual also asks whether the leftover error looks like noise or follows
a pattern (structure.py). A pattern is a mark, never a verdict: FAIL stays FAIL, and a PASS
becomes INDETERMINATE, "model structure suspect", with the numbers in the evidence.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from c5t.verification.packs.data import locks as lk
from c5t.verification.packs.data.criteria import Criteria, load_criteria
from c5t.verification.packs.data.dataset import DataSet
from c5t.verification.packs.data.hashing import tables_hash
from c5t.verification.packs.data.limits import check_limits as limits_report
from c5t.verification.packs.data.models import load_model
from c5t.verification.packs.data.residual import check_residuals
from c5t.verification.packs.data.result import CheckResult, InputError, Status, ToolMissingError
from c5t.verification.packs.data.schema import check_schemas
from c5t.verification.packs.data.sources import load, resolve

Check = Callable[[Mapping[str, Any], Path | None], CheckResult]
FILE_KEYS = ("log", "dbc", "eds", "csv")


def _base(data: Mapping[str, Any], base: Path | None) -> Path:
    root = base or Path.cwd()
    given = data.get("base_dir")
    if given is None:
        return root
    path = Path(str(given))
    return path if path.is_absolute() else root / path


def _locks(data: Mapping[str, Any]) -> dict[str, str]:
    raw = data.get("locks", {})
    if not isinstance(raw, Mapping) or not all(isinstance(v, str) for v in raw.values()):
        raise InputError("locks must map file names to 'sha256:<hex>' strings")
    return {str(k): v for k, v in raw.items()}


def data_locks(data: Mapping[str, Any], base: Path) -> list[lk.LockState]:
    spec = data.get("data")
    if not isinstance(spec, Mapping):
        raise InputError("data must be an object")
    keys = [k for k in FILE_KEYS if k in spec]
    if not keys:
        raise InputError("data names no file (log, dbc, eds or csv)")
    locks = _locks(data)
    return [lk.check_lock(str(spec[k]), resolve(base, spec[k], k), locks) for k in keys]


def criteria_lock(data: Mapping[str, Any], base: Path) -> tuple[Criteria, lk.LockState]:
    name = data.get("criteria")
    path = resolve(base, name, "criteria")
    return load_criteria(path), lk.check_lock(str(name), path, _locks(data))


def verdict(ok: bool, failure: str, states: list[lk.LockState], what: str) -> tuple[Status, str]:
    """Status from the check outcome and the locks it relies on."""
    altered = lk.changed(states)
    if altered:
        return Status.FAIL, f"locked file changed since it was locked: {', '.join(altered)}"
    if not ok:
        return Status.FAIL, failure
    unlocked = lk.missing(states)
    if unlocked:
        return Status.INDETERMINATE, f"{what}, but not locked: {', '.join(unlocked)}"
    return Status.PASS, f"{what}; matches the locked {', '.join(s.name for s in states)}"


def _result(
    value: float | None,
    unit: str,
    status: Status,
    evidence: dict[str, Any],
    reason: str,
    states: list[lk.LockState],
) -> CheckResult:
    evidence = evidence | {"locks": lk.summarize(states)}
    if status is Status.PASS:
        evidence["reference"] = {s.name: s.locked for s in states}
    return CheckResult(value, unit, status, evidence, reason)


def guarded(check: Check) -> Check:
    """Turn bad input into FAIL and a missing library into SKIPPED or FAIL."""

    def run(data: Mapping[str, Any], base: Path | None = None) -> CheckResult:
        try:
            return check(data, _base(data, base))
        except InputError as exc:
            return CheckResult(None, "", Status.FAIL, {}, f"bad input: {exc}")
        except ToolMissingError as exc:
            status = Status.SKIPPED if data.get("optional") is True else Status.FAIL
            return CheckResult(None, "", status, {}, str(exc))

    run.__doc__ = check.__doc__
    return run


@guarded
def check_hash(data: Mapping[str, Any], base: Path) -> CheckResult:
    """``data.hash``: every data file has the hash locked for it."""
    states = data_locks(data, base)
    evidence: dict[str, Any] = {}
    try:
        dataset = load(data["data"], base)
        evidence["content_sha256"] = tables_hash(dataset.tables)
        evidence["data"] = dataset.summary()
    except (InputError, ToolMissingError) as exc:
        evidence["content_sha256"] = None
        evidence["decode_error"] = str(exc)
    altered = lk.changed(states)
    status, reason = verdict(True, "", states, "data files hashed")
    if altered:
        reason = f"hash diverges from the lock: {', '.join(altered)}"
    return _result(float(len(altered)), "1", status, evidence, reason, states)


def _prepared(data: Mapping[str, Any], base: Path) -> tuple[Criteria, lk.LockState, DataSet]:
    criteria, state = criteria_lock(data, base)
    return criteria, state, load(data.get("data"), base)


@guarded
def check_schema(data: Mapping[str, Any], base: Path) -> CheckResult:
    """``data.schema``: tables, columns, finite floats, time increasing, row count, gaps."""
    criteria, state, dataset = _prepared(data, base)
    if not criteria.schemas:
        raise InputError("criteria have no [schema.<table>] section")
    report = check_schemas(dataset, criteria.schemas)
    evidence = {"tables": report.tables, "data": dataset.summary()}
    failure = f"schema not met in: {', '.join(report.failures())}"
    status, reason = verdict(report.ok, failure, [state], "schema met")
    return _result(float(len(report.failures())), "1", status, evidence, reason, [state])


@guarded
def check_limits(data: Mapping[str, Any], base: Path) -> CheckResult:
    """``data.limits``: each signal inside its physical range and rate limit."""
    criteria, state, dataset = _prepared(data, base)
    if not criteria.limits:
        raise InputError("criteria have no [limits.<signal>] section")
    report = limits_report(dataset, criteria.limits)
    evidence = {"signals": report.signals, "data": dataset.summary()}
    failure = f"physical limit broken by: {', '.join(report.failures())}"
    status, reason = verdict(report.ok, failure, [state], "all signals inside their limits")
    return _result(report.worst_margin(), "1", status, evidence, reason, [state])


@guarded
def check_residual(data: Mapping[str, Any], base: Path) -> CheckResult:
    """``data.residual``: model against measured data, within the locked tolerance."""
    criteria, state, dataset = _prepared(data, base)
    model = load_model(data.get("model"), base)
    shape = data.get("structure")
    if shape is not None and not isinstance(shape, Mapping):
        raise InputError("structure must be an object")
    report = check_residuals(dataset, model, criteria.residuals, dict(shape) if shape else None)
    states = [state, *data_locks(data, base)]
    evidence = {
        "signals": report.signals,
        "model": model.meta,
        "provenance": criteria.provenance,
        "data": dataset.summary(),
    }
    failure = f"residual above tolerance for: {', '.join(report.failures())}"
    what = f"model within tolerance of the {criteria.provenance} data"
    status, reason = verdict(report.ok, failure, states, what)
    if status is Status.PASS and report.suspects():
        status = Status.INDETERMINATE
        reason = f"{what}, but model structure suspect: {' | '.join(report.suspects())}"
    return _result(report.worst_ratio(), "1", status, evidence, reason, states)


CHECKS: dict[str, Check] = {
    "data.hash": check_hash,
    "data.schema": check_schema,
    "data.limits": check_limits,
    "data.residual": check_residual,
}
