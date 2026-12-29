"""Tests for reading verdicts and loading case files."""

import pytest

from c5t.verification.stress.cases import CaseError, load_cases
from c5t.verification.stress.needs import missing, probe
from c5t.verification.stress.verdict import Status, parse_status

GOOD = """
[[case]]
id = "a"
stage = "known_bad"
cmd = ["x"]
expect = ["FAIL"]
"""


def test_parse_status_takes_last_json_with_status():
    out = 'noise\n{"status": "PASS"}\n{"other": 1}\n{"status": "FAIL", "reason": "r"}\n'
    status, payload = parse_status(out)
    assert status is Status.FAIL
    assert payload["reason"] == "r"


@pytest.mark.parametrize("out", ["", "garbage", '{"status": "PA', '{"status": "MAYBE"}', "[1]"])
def test_parse_status_no_verdict(out):
    assert parse_status(out) == (None, None)


def test_load_good_and_duplicate(tmp_path):
    (tmp_path / "a.toml").write_text(GOOD)
    assert [c.id for c in load_cases([tmp_path / "a.toml"])] == ["a"]
    (tmp_path / "b.toml").write_text(GOOD)
    with pytest.raises(CaseError, match="duplicate"):
        load_cases([tmp_path / "a.toml", tmp_path / "b.toml"])


@pytest.mark.parametrize(
    ("swap", "msg"),
    [
        (('stage = "known_bad"', 'stage = "nope"'), "unknown stage"),
        (('expect = ["FAIL"]', 'expect = ["PASS"]\nfault = "boom"'), "unknown fault"),
        (('stage = "known_bad"', 'stage = "plumbing"'), None),
        (('expect = ["FAIL"]', 'expect = ["WHAT"]'), "WHAT"),
        (('stage = "known_bad"', 'stage = "repeat"'), "repeat >= 2"),
        (('cmd = ["x"]', "cmd = []"), "must not be empty"),
    ],
)
def test_load_refuses_bad_cases(tmp_path, swap, msg):
    text = GOOD.replace(*swap)
    if msg is None:  # plumbing that expects PASS
        text = text.replace('expect = ["FAIL"]', 'expect = ["PASS"]')
        msg = "never expect PASS"
    (tmp_path / "a.toml").write_text(text)
    with pytest.raises(CaseError, match=msg):
        load_cases([tmp_path / "a.toml"])


def test_needs(tmp_path, monkeypatch):
    monkeypatch.setenv("C5T_STRESS_T", "1")
    assert probe("which:python3") or probe("which:python")
    assert probe("module:json")
    assert probe(f"path:{tmp_path}")
    assert probe("env:C5T_STRESS_T")
    assert missing(("env:C5T_STRESS_NOPE", "module:json")) == ["env:C5T_STRESS_NOPE"]
    with pytest.raises(ValueError, match="unknown need"):
        probe("magic:x")
