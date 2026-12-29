"""Reads one check's input JSON: file paths, styles, report, locks and the optional flag."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from c5t.verification.packs.writing import __version__
from c5t.verification.packs.writing.hashing import canonical_json, lock_state, sha256_bytes
from c5t.verification.packs.writing.report import Sources, load_sources
from c5t.verification.packs.writing.result import BadInputError, CheckResult, Status
from c5t.verification.packs.writing.style import Style, load_style


@dataclass(frozen=True)
class CheckInput:
    """The input object of a check plus the folder its relative paths start from."""

    data: dict[str, Any]
    base: Path

    @property
    def optional(self) -> bool:
        return bool(self.data.get("optional", False))

    @property
    def locks(self) -> dict[str, str]:
        locks = self.data.get("locks", {})
        if not isinstance(locks, dict):
            raise BadInputError("locks must be an object of path -> sha256")
        return locks

    def path(self, key: str) -> Path:
        value = self.data.get(key)
        if not isinstance(value, str) or not value:
            raise BadInputError(f"input needs {key!r}")
        path = self.base / value
        if not path.exists():
            raise BadInputError(f"{key} not found: {value}")
        return path

    def has(self, key: str) -> bool:
        return key in self.data

    def style(self, key: str = "style") -> Style:
        value = self.data.get(key)
        if not isinstance(value, str) or not value:
            raise BadInputError(f"input needs {key!r}")
        return load_style(value, None if value.startswith("builtin:") else self.base)

    def sources(self) -> Sources:
        return load_sources(self.path("report"))

    def style_lock(self, key: str = "style") -> str:
        """``builtin`` for a style shipped in the pack, else the lock state of the style file."""
        value = str(self.data.get(key, ""))
        if value.startswith("builtin:"):
            return "builtin"
        return self.lock(self.base / value)

    def lock(self, path: Path) -> str:
        """Lock state of a file, keyed by its path relative to the input folder."""
        key = Path(os.path.relpath(path.resolve(), self.base.resolve())).as_posix()
        return lock_state(path, self.locks, key)

    def evidence(self, style: Style | None = None) -> dict[str, Any]:
        found: dict[str, Any] = {
            "pack": f"c5t-writing {__version__}",
            "input_hash": sha256_bytes(canonical_json(self.data)),
        }
        if style is not None:
            found["style"] = {
                "name": style.name,
                "version": style.version,
                "hash": style.source_hash,
                "stand_in": style.stand_in,
                "language": style.language,
                "lock": self.style_lock(),
            }
        return found


def result(
    status: Status, value: float | None, reason: str, evidence: dict[str, Any], unit: str = "count"
) -> CheckResult:
    return CheckResult(value=value, unit=unit, status=status, evidence=evidence, reason=reason)


LOCKED = ("locked", "builtin")


def locked_reference(evidence: dict[str, Any]) -> dict[str, Any] | None:
    """The locked things a PASS leans on (styles, equations, reference file), or None."""
    found: dict[str, Any] = {}
    for key in ("style", "second_style"):
        style = evidence.get(key)
        if isinstance(style, dict) and style.get("lock") in LOCKED:
            found[key] = {k: style[k] for k in ("name", "version", "hash", "lock")}
    if evidence.get("equations_lock") == "locked":
        found["equations"] = "locked"
    if evidence.get("reference_lock") == "locked":
        found["reference_file"] = evidence.get("reference_file")
    return found or None


def count_result(
    problems: list[str], evidence: dict[str, Any], passed: str, lock: str = "locked"
) -> CheckResult:
    """FAIL with problems; PASS only when it names a locked reference, else INDETERMINATE."""
    evidence = {**evidence, "problems": problems}
    if problems:
        return result(Status.FAIL, len(problems), problems[0], evidence)
    if lock == "changed":
        return result(Status.FAIL, 0, "locked file changed", evidence)
    if lock == "unlocked":
        return result(Status.INDETERMINATE, 0, "reference file has no lock", evidence)
    reference = locked_reference(evidence)
    if reference is None:
        return result(Status.INDETERMINATE, 0, "no locked reference to check against", evidence)
    return result(Status.PASS, 0, passed, {**evidence, "reference": reference})
