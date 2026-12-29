"""Tests the shared check result: the PASS, reason and SKIPPED rules and the JSON forms."""

import math

import pytest

from c5t.core.check_result import CheckResult, Status, json_safe, worst


class Loose(CheckResult):
    skip_reasons = None
    nonfinite = "keep"


class Text(CheckResult):
    skip_reasons = ("tool_missing", "license_missing")
    nonfinite = "text"
    str_keys = True


def test_pass_needs_reference():
    with pytest.raises(ValueError, match="locked reference"):
        CheckResult(1.0, "V", Status.PASS, {}, "ok")
    assert CheckResult(1.0, "V", Status.PASS, {"reference": "eq 10.8"}, "ok").status is Status.PASS


def test_reason_and_skip_rules():
    with pytest.raises(ValueError, match="reason"):
        CheckResult(None, "", Status.FAIL, {}, "")
    with pytest.raises(ValueError, match="SKIPPED needs"):
        CheckResult(None, "", Status.SKIPPED, {}, "license_missing: matlab")
    assert Text(None, "", Status.SKIPPED, {}, "license_missing: matlab").reason


def test_any_skip_reason_but_pass_still_needs_reference():
    skipped = Loose(math.inf, "s", Status.SKIPPED, {}, "tool missing: x")
    assert skipped.to_dict()["value"] == math.inf
    with pytest.raises(ValueError, match="locked reference"):
        Loose(1.0, "s", Status.PASS, {}, "ok")


def test_json_forms():
    data = {1: [math.nan, math.inf, -math.inf, 2.0]}
    assert json_safe(data) == {1: [None, None, None, 2.0]}
    assert json_safe(data, "text", True) == {"1": ["nan", "inf", "-inf", 2.0]}
    assert json_safe(data, "keep") is data
    out = Text(math.inf, "V", Status.FAIL, {2: math.nan}, "over").to_dict()
    assert out == {
        "value": "inf",
        "unit": "V",
        "status": "FAIL",
        "evidence": {"2": "nan"},
        "reason": "over",
    }


def test_worst():
    assert worst([Status.PASS, Status.FAIL, Status.SKIPPED]) is Status.FAIL
    assert worst([]) is Status.INDETERMINATE
