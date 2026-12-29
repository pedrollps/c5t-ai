"""Tests the toolchain pins: Lean pin, Mathlib revision and the toolchain hash."""

import json

from c5t.verification.packs.lean import toolchain
from c5t.verification.packs.lean.result import Status, worst


def test_pins_and_hash(tmp_path, project):
    assert toolchain.lean_pin(project) == "leanprover/lean4:v4.37.0"
    assert toolchain.lean_pin(tmp_path) == "unpinned"
    assert toolchain.mathlib_rev(project) == "unresolved"
    before = toolchain.toolchain_hash(project)
    manifest = {"packages": [{"name": "aesop", "rev": "x"}, {"name": "mathlib", "rev": "abc"}]}
    (project / "lake-manifest.json").write_text(json.dumps(manifest))
    assert toolchain.mathlib_rev(project) == "abc"
    assert toolchain.toolchain_hash(project) != before
    (project / "lake-manifest.json").write_text(json.dumps({"packages": []}))
    assert toolchain.mathlib_rev(project) == "unresolved"


def test_worst_order():
    assert worst([Status.PASS, Status.SKIPPED]) is Status.SKIPPED
    assert worst([Status.INDETERMINATE, Status.FAIL, Status.PASS]) is Status.FAIL
    assert worst([]) is Status.INDETERMINATE
