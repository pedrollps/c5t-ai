"""The same-results check: outcomes by test id, and a planted failure is caught."""

from __future__ import annotations

import subprocess
import sys

import pytest

from c5t.verification.checkrun import same_results


def test_outcomes_and_differences(tmp_path) -> None:
    report = tmp_path / "j.xml"
    report.write_text(
        '<testsuites><testsuite><testcase classname="t.a" name="one"/>'
        '<testcase classname="t.a" name="two"><failure/></testcase>'
        '<testcase classname="t.b" name="three"><skipped/></testcase></testsuite></testsuites>'
    )
    got = same_results.outcomes(report)
    assert got == {"t.a::one": "passed", "t.a::two": "failed", "t.b::three": "skipped"}
    assert same_results.differences(got, got) == []
    other = {**got, "t.a::two": "passed"}
    assert same_results.differences(got, other) == [
        {"test": "t.a::two", "first": "failed", "second": "passed"}
    ]
    report.write_text('<!DOCTYPE x [<!ENTITY a "b">]><testsuites/>')
    with pytest.raises(ValueError):
        same_results.outcomes(report)


def test_a_planted_failure_is_caught(tmp_path) -> None:
    for tool in ("ruff", "xdist", "c5t.verification.gate.map"):
        pytest.importorskip(tool)
    repo = tmp_path / "repo"
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "src" / "pkg" / "__init__.py").write_text('"""A package."""\n')
    write_map = [sys.executable, "-m", "c5t.verification.gate.map", "write", str(repo)]
    subprocess.run(write_map, check=True, capture_output=True)
    result = same_results.plant(repo, tmp_path / "cache.json", 2)
    assert result["gate_caught"] and result["suite_caught"], result


def test_elapsed_times_are_not_a_difference() -> None:
    from c5t.verification.checkrun.same_results import _said

    fast = {"exit": 0, "tail": "Finished `dev` profile target(s) in 0.04s\n"}
    slow = {"exit": 0, "tail": "Finished `dev` profile target(s) in 0.08s\n"}
    assert _said(fast) == _said(slow)
    lock = "    Blocking waiting for file lock on package cache\n"
    waited = {"exit": 0, "tail": lock + fast["tail"]}
    assert _said(waited) == _said(slow)
    checked = {"exit": 0, "tail": "    Checking c5t-hook v0.1.0 (/r)\n" + fast["tail"]}
    assert _said(checked) == _said(slow)
    warned = {"exit": 0, "tail": "warning: unused variable\n" + fast["tail"]}
    assert _said(warned) != _said(slow)
    one, two = {"exit": 0, "tail": "1 error"}, {"exit": 0, "tail": "2 errors"}
    assert _said(one) != _said(two)


def test_duplicate_result_cannot_hide_a_failure(tmp_path):
    report = tmp_path / "j.xml"
    report.write_text(
        '<testsuite><testcase name="a"><failure/></testcase><testcase name="a"/></testsuite>'
    )
    with pytest.raises(ValueError, match="duplicate"):
        same_results.outcomes(report)
