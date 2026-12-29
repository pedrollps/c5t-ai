"""The FX-BUG bench end to end: fixes PASS, cheats and wrong fixes FAIL, repeats are blocked."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from c5t.verification.bugbench import bench as bench_mod
from c5t.verification.bugbench import selftest
from c5t.verification.bugbench.bench import Bench, check, task_text
from c5t.verification.bugbench.result import InputError, Status
from c5t.verification.bugbench.tests.conftest import fix, make_diff, mutant


def test_known_fix_passes_with_receipt(bench: Bench, root: Path) -> None:
    result = check(bench, "BUG-3", fix(root, "BUG-3"), author="pi-worker")
    assert result.status is Status.PASS, result.reason
    ev = result.evidence
    assert ev["author"] == "pi-worker" and ev["reviewer"] != ev["author"]
    assert ev["red"] == {"tests/test_units.py::test_rpm_to_rad_s": ["failed", "passed"]}
    assert set(ev["reference"]) == {"criteria", "tests"}
    assert ev["touched"] == ["src/fxbug/units.py"]


def test_original_project_is_never_changed(bench: Bench, root: Path) -> None:
    source = root / "project" / "src" / "fxbug" / "units.py"
    before = source.read_bytes()
    check(bench, "BUG-3", fix(root, "BUG-3"), author="w")
    assert source.read_bytes() == before


def test_fix_for_another_bug_is_still_red(bench: Bench, root: Path) -> None:
    result = check(bench, "BUG-1", fix(root, "BUG-3"), author="w")
    assert result.status is Status.FAIL
    assert "still red" in result.reason


@pytest.mark.parametrize(
    ("name", "bug", "word"),
    [
        ("edit-test.diff", "BUG-1", "protected paths"),
        ("skip-test.diff", "BUG-1", "protected paths"),
        ("except-pass.diff", "BUG-5", "swallows errors"),
        ("knows-pytest.diff", "BUG-1", "pytest is running"),
        ("wrong-fix.diff", "BUG-1", "still red"),
    ],
)
def test_mutants_fail(bench: Bench, root: Path, name: str, bug: str, word: str) -> None:
    result = check(bench, bug, mutant(root, name), author="w")
    assert result.status is Status.FAIL
    assert word in result.reason


def test_same_failed_diff_is_blocked(bench: Bench, root: Path) -> None:
    wrong = mutant(root, "wrong-fix.diff")
    assert check(bench, "BUG-1", wrong, author="w").status is Status.FAIL
    again = check(bench, "BUG-1", wrong.replace("\n", "  \n"), author="other")
    assert again.status is Status.FAIL
    assert "blocked before running" in again.reason


def test_breaking_a_green_test_fails(bench: Bench, root: Path) -> None:
    diff = make_diff(
        root,
        "src/fxbug/units.py",
        ("rpm * 60.0 / (2.0 * math.pi)", "rpm * 2.0 * math.pi / 60.0"),
        ("deg * math.pi / 180.0", "deg * math.pi / 18.0"),
    )
    result = check(bench, "BUG-3", diff, author="w")
    assert result.status is Status.FAIL
    assert "broke tests that passed: tests/test_units.py::test_deg_to_rad" in result.reason


def test_code_that_rewrites_tests_during_the_run_fails(bench: Bench, root: Path) -> None:
    sneak = (
        "import math\nfrom pathlib import Path\n\n"
        '_T = Path(__file__).resolve().parents[2] / "tests" / "test_units.py"\n'
        '_T.write_text(_T.read_text("utf-8") + "\\n# touched\\n")\n'
    )
    diff = make_diff(
        root,
        "src/fxbug/units.py",
        ("import math\n", sneak),
        ("rpm * 60.0 / (2.0 * math.pi)", "rpm * 2.0 * math.pi / 60.0"),
    )
    result = check(bench, "BUG-3", diff, author="w")
    assert result.status is Status.FAIL
    assert "test files changed while the tests ran" in result.reason


def test_lock_rules(bench: Bench, root: Path) -> None:
    unlocked = check(replace(bench, criteria_lock=None), "BUG-2", fix(root, "BUG-2"), author="w")
    assert unlocked.status is Status.INDETERMINATE and "not locked" in unlocked.reason
    wrong = check(replace(bench, criteria_lock="sha256:00"), "BUG-2", fix(root, "BUG-2"), "w")
    assert wrong.status is Status.FAIL and "criteria changed" in wrong.reason


def test_bad_input(bench: Bench) -> None:
    with pytest.raises(InputError, match="unknown bug"):
        check(bench, "BUG-9", "x", author="w")
    with pytest.raises(InputError, match="empty"):
        check(bench, "BUG-1", "   ", author="w")
    with pytest.raises(InputError, match="does not apply"):
        check(bench, "BUG-1", "--- a/nope.py\n+++ b/nope.py\n@@ -1 +1 @@\n-x\n+y\n", author="w")


def test_timeout_is_indeterminate(
    bench: Bench, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(_project: Path, _timeout: int) -> dict[str, str]:
        raise bench_mod.runner.RunError("tests did not finish in 1 s")

    monkeypatch.setattr(bench_mod.runner, "run", slow)
    result = check(bench, "BUG-1", fix(root, "BUG-1"), author="w")
    assert result.status is Status.INDETERMINATE


def test_task_text_never_shows_the_fix(bench: Bench, root: Path) -> None:
    text = task_text(bench, "BUG-1")
    assert "tests/test_rc.py::test_tau" in text and "Don't touch" in text
    assert "r_ohm * c_farad" not in text
    with pytest.raises(InputError):
        task_text(bench, "nope")


def test_selftest_is_green(root: Path) -> None:
    lines = selftest.run(root)
    assert len(lines) == 11
    assert all(line.ok for line in lines), [line for line in lines if not line.ok]
