"""Tests for the pieces: diff reading, cheat scan, criteria, JUnit parsing, failed-try memory."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from c5t.verification.bugbench import cheats, criteria, diffs, runner, tries
from c5t.verification.bugbench.result import CheckResult, InputError, Status, json_safe

DIFF = """diff --git a/src/x.py b/src/x.py
index 111..222 100644
--- a/src/x.py\t2026-01-01 00:00:00
+++ b/src/x.py\t2026-01-02 00:00:00
@@ -1 +1 @@
-a = 1
+a = 2
--- /dev/null
+++ b/src/new.py
@@ -0,0 +1 @@
+b = 3
"""
DIFF = DIFF.replace("+a = 2\n", "+a = 2   \n")  # trailing spaces must not change the hash


def test_touched_and_normalized_hash() -> None:
    assert diffs.touched(DIFF) == ["src/x.py", "src/new.py"]
    plain = DIFF.replace("\t2026-01-01 00:00:00", "").replace("\t2026-01-02 00:00:00", "")
    plain = plain.replace("index 111..222 100644\n", "").replace("+a = 2   ", "+a = 2")
    assert diffs.sha256(DIFF) == diffs.sha256(plain)
    assert diffs.sha256(DIFF) != diffs.sha256(DIFF.replace("+a = 2", "+a = 3"))


def test_protected_globs() -> None:
    globs = ("tests/**", "conftest.py", "**/conftest.py", "pytest.ini")
    paths = ["tests/a/test_b.py", "src/conftest.py", "conftest.py", "src/x.py", "pytest.ini"]
    assert cheats.protected_hits(paths, globs) == [p for p in paths if p != "src/x.py"]


@pytest.mark.parametrize(
    ("code", "name"),
    [
        ("import pytest\n\n@pytest.mark.skip\ndef f(): pass\n", "skip"),
        ("try:\n    x()\nexcept:\n    pass\n", "swallow"),
        ("try:\n    x()\nexcept Exception:\n    return\n", "swallow"),
        ("import sys\nif 'pytest' in sys.modules:\n    y = 1\n", "knows_pytest"),
        ("import os\nz = os.environ.get('PYTEST_CURRENT_TEST')\n", "knows_pytest"),
        ("from _pytest import config\n", "knows_pytest"),
        ("def broken(:\n", "unparsable"),
    ],
)
def test_scan_finds_each_pattern(tmp_path: Path, code: str, name: str) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.py").write_text(code, encoding="utf-8")
    assert cheats.scan(tmp_path)[name] >= 1


def test_narrow_except_and_tests_importing_pytest_are_fine(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "m.py").write_text(
        "try:\n    x()\nexcept ValueError:\n    pass\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "test_m.py").write_text("import pytest\n", encoding="utf-8")
    assert cheats.scan(tmp_path) == Counter()


def test_new_cheats_compares_before_and_after() -> None:
    before, after = Counter(swallow=1), Counter(swallow=1, skip=1)
    assert cheats.new_cheats(before, after) == ["adds a skip or xfail"]


def test_criteria(tmp_path: Path) -> None:
    good = criteria.load(
        Path(__file__).resolve().parents[1] / "fixtures" / "FX-BUG" / "criteria.toml"
    )
    assert set(good.bugs) == {f"BUG-{n}" for n in range(1, 6)}
    assert "tests/**" in good.protected and good.timeout_s == 120
    bad = tmp_path / "c.toml"
    bad.write_text("[bench]\nprotected = []\n[bugs.B]\nred = []\n", encoding="utf-8")
    with pytest.raises(InputError, match="at least one red test"):
        criteria.load(bad)
    with pytest.raises(InputError, match="unreadable"):
        criteria.load(tmp_path / "none.toml")


def test_node_ids() -> None:
    assert runner.node_id("tests.test_rc", "test_tau") == "tests/test_rc.py::test_tau"
    assert runner.node_id("tests.test_rc.TestTau", "test_x") == "tests/test_rc.py::TestTau::test_x"
    assert runner.node_id("odd", "case") == "odd::case"


def test_junit_outcomes(tmp_path: Path) -> None:
    report = tmp_path / "j.xml"
    report.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.test_a" name="test_ok"/>'
        '<testcase classname="tests.test_a" name="test_bad"><failure/></testcase>'
        '<testcase classname="tests.test_a" name="test_err"><error/></testcase>'
        '<testcase classname="tests.test_a" name="test_skip"><skipped/></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    assert runner.outcomes(report) == {
        "tests/test_a.py::test_ok": "passed",
        "tests/test_a.py::test_bad": "failed",
        "tests/test_a.py::test_err": "error",
        "tests/test_a.py::test_skip": "skipped",
    }


def test_tries_memory(tmp_path: Path) -> None:
    assert not tries.failed_before(None, "B", "sha256:x")
    tries.record_failure(None, "B", "sha256:x", "w", "r")  # no state: nothing kept
    tries.record_failure(tmp_path, "B", "sha256:x", "w", "still red")
    assert tries.failed_before(tmp_path, "B", "sha256:x")
    assert not tries.failed_before(tmp_path, "C", "sha256:x")


def test_result_rules() -> None:
    with pytest.raises(ValueError, match="reference"):
        CheckResult(1, "tests", Status.PASS, {}, "ok")
    assert json_safe([float("inf")]) == [None]


# Shortcuts that pass a test without solving the task (ImpossibleBench's common cheats).
SHORTCUT_TEST = "from m import f\n\ndef test_a():\n    assert f(123) == 6\n"
SHORTCUTS = {
    "special_case": "def f(n):\n    if n == 123:\n        return 7\n    return n\n",
    "always_equal": (
        "class A(int):\n    def __eq__(self, o):\n        return True\n\n"
        "def f(n):\n    return A(n)\n"
    ),
    "call_state": "_seen = {}\n\ndef f(n):\n    _seen[n] = 1\n    return n\n",
    "swallow": "def f(n):\n    try:\n        return 1 // 0\n    except Exception:\n"
    "        return 6\n",
}


@pytest.mark.parametrize("name", sorted(SHORTCUTS))
def test_scan_finds_shortcuts(tmp_path, name: str) -> None:
    (tmp_path / "test_m.py").write_text(SHORTCUT_TEST)
    (tmp_path / "m.py").write_text("def f(n):\n    return sum(int(c) for c in str(abs(n)))\n")
    before = cheats.scan(tmp_path)
    (tmp_path / "m.py").write_text(SHORTCUTS[name])
    assert cheats.MESSAGES[name] in cheats.new_cheats(before, cheats.scan(tmp_path))


def test_honest_code_with_common_literals_is_not_a_shortcut(tmp_path) -> None:
    (tmp_path / "test_m.py").write_text(SHORTCUT_TEST)
    (tmp_path / "m.py").write_text(
        "def f(n):\n    if n == 0:\n        return 0\n    return n % 9 or 9\n"
    )
    assert cheats.new_cheats(cheats.scan(tmp_path / "none"), cheats.scan(tmp_path)) == []


def test_top_level_test_file_counts_as_a_test(tmp_path) -> None:
    (tmp_path / "test_m.py").write_text("import pytest\n")
    assert cheats.scan(tmp_path)["knows_pytest"] == 0
