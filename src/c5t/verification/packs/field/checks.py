"""The field pack's check for the judge: `field.fem` takes the JSON input, returns a CheckResult.

Input (paths relative to ``base_dir``, itself relative to the input file's folder)::

    {"case": "slab.toml", "model": "slab_model.toml", "criteria": "criteria.toml",
     "locks": {"slab.toml": "sha256:...", "criteria.toml": "sha256:..."},
     "optional": false}

Verdict, in this order (a pack can only lower a verdict):
1. a locked file changed: FAIL;
2. fewer mesh levels than the criteria ask: INDETERMINATE (no convergence study);
3. model boundaries don't match the case's: FAIL;
4. the error stops shrinking (last order below min_order): FAIL, the model converges to
   something else (a swapped boundary value lands here);
5. converging but the finest error is above max_rel_error: INDETERMINATE (mesh too coarse);
6. a boundary reaction (heat or charge) off by more than max_balance: FAIL;
7. case or criteria not locked: INDETERMINATE;
8. otherwise PASS, naming the locks as the reference.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from . import case_file, criteria, locks, meshes, model_file, poisson
from .case_file import Case
from .ccx_beam import ccx_beam
from .convergence import Study, converges, study
from .hashing import mesh_sha256, sha256_file, solver_setup, solver_sha256
from .result import CapStoppedError, CheckResult, InputError, Status, ToolMissingError

Check = Callable[[Mapping[str, Any], Path | None], CheckResult]


def _path(data: Mapping[str, Any], base: Path, key: str) -> tuple[str, Path]:
    name = data.get(key)
    if not isinstance(name, str) or not name:
        raise InputError(f"input needs a file name under {key!r}")
    given = data.get("base_dir")
    root = base if given is None else (base / str(given))
    path = Path(name) if Path(name).is_absolute() else root / name
    if not path.is_file():
        raise InputError(f"{key} file not found: {name}")
    return name, path


def _locks(data: Mapping[str, Any]) -> dict[str, str]:
    raw = data.get("locks", {})
    if not isinstance(raw, Mapping) or not all(isinstance(v, str) for v in raw.values()):
        raise InputError("locks must map file names to 'sha256:<hex>' strings")
    return {str(k): v for k, v in raw.items()}


def _balance(case: Case, got: dict[str, float]) -> dict[str, dict[str, float]]:
    scale = case.balance_scale()
    return {
        name: {"expected": want, "got": got[name], "rel": abs(got[name] - want) / scale}
        for name, want in case.reactions().items()
    }


def _run_study(case: Case, model: model_file.Model) -> tuple[Study, poisson.Solved]:
    errors: list[float] = []
    finest: poisson.Solved | None = None
    for level in model.levels:
        mesh, sets, source = meshes.build(case, level)
        finest = poisson.solve(
            mesh, sets, model.values, (model.coefficient, model.source), case.exact, source
        )
        errors.append(finest.rel_l2)
    if finest is None:
        raise ValueError("the model lists no mesh levels")
    return study(model.levels, tuple(errors)), finest


def _verdict(
    found: Study, worst_balance: float, crit: criteria.Criteria, unlocked: list[str]
) -> tuple[Status, str]:
    if not converges(found, crit.min_order):
        return Status.FAIL, (
            f"error stops shrinking (last order {found.last_order}, needs "
            f"{crit.min_order}): the model converges to another answer"
        )
    if found.finest_error > crit.max_rel_error:
        return Status.INDETERMINATE, (
            f"mesh too coarse: finest error {found.finest_error:.3g} "
            f"above {crit.max_rel_error:.3g} though it converges"
        )
    if worst_balance > crit.max_balance:
        return Status.FAIL, (
            f"boundary balance off by {worst_balance:.3g} (limit {crit.max_balance:.3g})"
        )
    if unlocked:
        return Status.INDETERMINATE, f"matches, but not locked: {', '.join(unlocked)}"
    return Status.PASS, "matches the closed form, converges and balances"


def _short(case: Case, model: model_file.Model, crit: criteria.Criteria) -> CheckResult | None:
    """Early answers that need no solve: too few levels, or boundaries that don't match."""
    if len(model.levels) < crit.min_levels:
        return CheckResult(
            None,
            case.unit,
            Status.INDETERMINATE,
            {"levels": list(model.levels)},
            f"convergence study needs {crit.min_levels} mesh levels, model has {len(model.levels)}",
        )
    if model.kind != case.kind or set(model.values) != set(case.values()):
        return CheckResult(
            None,
            case.unit,
            Status.FAIL,
            {"model_boundaries": sorted(model.values), "case_boundaries": sorted(case.values())},
            f"model is for {model.kind!r} with other boundaries than case {case.kind!r}",
        )
    return None


def fem(data: Mapping[str, Any], base: Path) -> CheckResult:
    lock_map = _locks(data)
    case_name, case_path = _path(data, base, "case")
    crit_name, crit_path = _path(data, base, "criteria")
    _, model_path = _path(data, base, "model")
    states = [
        locks.check(case_name, case_path, lock_map),
        locks.check(crit_name, crit_path, lock_map),
    ]
    evidence: dict[str, Any] = {"locks": {s.name: s.to_dict() for s in states}}
    altered = locks.named(states, "changed")
    if altered:
        return CheckResult(
            None,
            "",
            Status.FAIL,
            evidence,
            f"locked file changed since it was locked: {', '.join(altered)}",
        )
    case, crit, model = (
        case_file.load(case_path),
        criteria.load(crit_path),
        model_file.load(model_path),
    )
    early = _short(case, model, crit)
    if early is not None:
        return early
    found, finest = _run_study(case, model)
    balance = _balance(case, finest.reactions)
    worst = max(b["rel"] for b in balance.values())
    status, reason = _verdict(found, worst, crit, locks.named(states, "missing"))
    setup = solver_setup(model.element)
    evidence |= {
        "case": case.kind,
        "convergence": found.rows(),
        "balance": balance,
        "model_sha256": sha256_file(model_path),
        "mesh_sha256": mesh_sha256(finest.mesh),
        "finest_nodes": finest.nodes,
        "solver": setup,
        "solver_sha256": solver_sha256(setup),
        "criteria_sha256": crit.sha256,
    }
    if status is Status.PASS:
        evidence["reference"] = {s.name: s.actual for s in states}
    return CheckResult(found.finest_error, "1", status, evidence, reason)


def guarded(check: Callable[[Mapping[str, Any], Path], CheckResult]) -> Check:
    """Bad input gives FAIL; a missing library gives SKIPPED when optional, otherwise FAIL."""

    def run(data: Mapping[str, Any], base: Path | None = None) -> CheckResult:
        try:
            return check(data, base or Path.cwd())
        except InputError as exc:
            return CheckResult(None, "", Status.FAIL, {}, f"input error: {exc}")
        except ToolMissingError as exc:
            status = Status.SKIPPED if data.get("optional") is True else Status.FAIL
            return CheckResult(None, "", status, {}, f"tool_missing: {exc}")
        except CapStoppedError as exc:  # a stopped solver says nothing about the answer
            return CheckResult(None, "", Status.INDETERMINATE, {}, f"stopped by a cap: {exc}")

    return run


CHECKS: dict[str, Check] = {"field.fem": guarded(fem), "field.ccx_beam": guarded(ccx_beam)}
