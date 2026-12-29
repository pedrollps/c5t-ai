"""Runs the real proofs with Lean and Mathlib; skipped cleanly when the toolchain isn't there.

On the PC, after installing the pinned toolchain and fetching Mathlib (README), these
must pass. In the cloud on 2026-12-23 they were skipped: Lean could not be downloaded.
"""

import subprocess

import pytest

from c5t.verification.packs.lean import backends, checks, registry
from c5t.verification.packs.lean.result import Status, ToolMissingError
from c5t.verification.packs.lean.tests.conftest import PROJECT, edit


def _lean_ready() -> str:
    try:
        lake = backends.find_lake()
    except ToolMissingError as exc:
        return str(exc)
    if not (PROJECT / ".lake" / "packages" / "mathlib").is_dir():
        return "Mathlib not fetched in the proof project"
    try:
        out = subprocess.run(
            [lake, "env", "lean", "--version"], cwd=PROJECT, capture_output=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"lake does not run: {exc}"
    return "" if out.returncode == 0 else "the pinned toolchain does not start"


WHY = _lean_ready()
pytestmark = [pytest.mark.lean, pytest.mark.skipif(bool(WHY), reason=WHY or "ready")]


@pytest.mark.parametrize("backend", ["lake", "auto"])
def test_all_claims_are_proved(backend):
    res = checks.check_theorem({"backend": backend}, PROJECT)
    assert res.status is Status.PASS, res.reason
    assert res.value == len(registry.load(registry.DEFAULT_REGISTRY))


def test_a_broken_proof_fails(tmp_path):
    import shutil

    proj = tmp_path / "proofs"
    shutil.copytree(PROJECT, proj, symlinks=True)
    old = "    rw [e, mul_div_assoc, div_self hD, mul_one]"
    edit(proj / "C5tProofs/DcMotor.lean", old, "    rw [e]")
    data = {"project": str(proj), "backend": "lake", "claims": ["LEAN-DCM-STEADY"]}
    res = checks.check_theorem(data, tmp_path)
    assert res.status is Status.FAIL and "does not compile" in res.reason
