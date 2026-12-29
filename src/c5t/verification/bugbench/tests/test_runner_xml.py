"""The bug bench refuses a test report that carries XML entities (pytest never writes them)."""

import pytest

from c5t.verification.bugbench.runner import RunError, outcomes


def test_entities_are_refused(tmp_path):
    report = tmp_path / "report.xml"
    report.write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><testsuites/>')
    with pytest.raises(RunError, match="DOCTYPE"):
        outcomes(report)


def test_plain_report_reads(tmp_path):
    report = tmp_path / "report.xml"
    report.write_text(
        '<testsuites><testsuite><testcase classname="tests.test_a" name="t1"/>'
        '<testcase classname="tests.test_a" name="t2"><failure/></testcase>'
        "</testsuite></testsuites>"
    )
    assert sorted(outcomes(report).values()) == ["failed", "passed"]
