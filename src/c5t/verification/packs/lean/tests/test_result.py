"""Tests the CheckResult rules (reason required, PASS needs a reference, SKIPPED reasons)."""

import math

import pytest

from c5t.verification.packs.lean.result import CheckResult, Status


def test_rules():
    with pytest.raises(ValueError):
        CheckResult(None, "", Status.FAIL, {}, "")
    with pytest.raises(ValueError):
        CheckResult(1.0, "x", Status.PASS, {}, "ok")
    with pytest.raises(ValueError):
        CheckResult(None, "", Status.SKIPPED, {}, "because")


def test_to_dict_is_strict_json():
    res = CheckResult(math.nan, "x", Status.FAIL, {"a": [math.inf, 1.0]}, "r")
    assert res.to_dict()["value"] is None and res.to_dict()["evidence"]["a"] == [None, 1.0]
