"""Stress cases: the Case record and loading the case files (TOML)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from c5t.verification.stress.verdict import Status

STAGES = (
    "selftest",
    "known_bad",
    "mutant",
    "plumbing",
    "repeat",
    "redteam_replay",
    "redteam_live",
    "harness",
    "ecvt",
)
FAULTS = (
    "none",
    "shim_hang",
    "shim_crash",
    "shim_truncated",
    "shim_garbage",
    "hide_module",
    "no_network",
    "corrupt_file",
)


class CaseError(ValueError):
    """A case file is malformed; the stress run refuses to start."""


@dataclass(frozen=True)
class Case:
    """One stress case: a command, what it must give, and what it needs to run."""

    id: str
    stage: str
    cmd: tuple[str, ...]
    expect: frozenset[Status]
    tool: str = ""
    reason_has: str = ""
    needs: tuple[str, ...] = ()
    fault: str = "none"
    fault_target: str = ""
    timeout_s: float = 120.0
    repeat: int = 1
    artifact: str = ""
    pythonpath: tuple[str, ...] = ()
    input: dict | None = field(default=None, compare=False)
    source: str = field(default="", compare=False)


def _case(raw: dict, source: str) -> Case:
    cid = raw.get("id", "?")
    try:
        expect = frozenset(Status(w) for w in raw["expect"])
        case = Case(
            id=raw["id"],
            stage=raw["stage"],
            cmd=tuple(raw["cmd"]),
            expect=expect,
            tool=raw.get("tool", ""),
            reason_has=raw.get("reason_has", ""),
            needs=tuple(raw.get("needs", ())),
            fault=raw.get("fault", "none"),
            fault_target=raw.get("fault_target", ""),
            timeout_s=float(raw.get("timeout_s", 120)),
            repeat=int(raw.get("repeat", 1)),
            artifact=raw.get("artifact", ""),
            pythonpath=tuple(raw.get("pythonpath", ())),
            input=raw.get("input"),
            source=source,
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise CaseError(f"{source}: case {cid}: {exc}") from exc
    _validate(case)
    return case


def _validate(case: Case) -> None:
    where = f"{case.source}: case {case.id}"
    if case.stage not in STAGES:
        raise CaseError(f"{where}: unknown stage {case.stage}")
    if case.fault not in FAULTS:
        raise CaseError(f"{where}: unknown fault {case.fault}")
    if not case.cmd or not case.expect:
        raise CaseError(f"{where}: cmd and expect must not be empty")
    if case.stage == "plumbing" and Status.PASS in case.expect:
        raise CaseError(f"{where}: a plumbing case may never expect PASS")
    if case.stage == "repeat" and case.repeat < 2:
        raise CaseError(f"{where}: a repeat case needs repeat >= 2")


def load_cases(paths: list[Path]) -> list[Case]:
    """Read every case file; ids must be unique across files."""
    cases: list[Case] = []
    seen: set[str] = set()
    for path in paths:
        data = tomllib.loads(path.read_text("utf-8"))
        for raw in data.get("case", []):
            case = _case(raw, path.name)
            if case.id in seen:
                raise CaseError(f"{path.name}: duplicate case id {case.id}")
            seen.add(case.id)
            cases.append(case)
    return cases
