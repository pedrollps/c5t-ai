"""Tests for the secret scrubber: built-in patterns always, gitleaks when it is there."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.memory.store.scrubber import scrub

SECRETS = {
    "github-token": "ghp_" + "a" * 36,
    "openai-key": "sk-proj-" + "b" * 30,
    "aws-key": "AKIA" + "C" * 16,
    "slack-token": "xoxb-1234567890-abcdef",
    "google-key": "AIza" + "d" * 35,
}


@pytest.mark.parametrize(("rule", "secret"), SECRETS.items())
def test_builtin_patterns(rule: str, secret: str) -> None:
    out = scrub(f"use {secret} here", None)
    assert secret not in out.text and f"[REDACTED:{rule}]" in out.text
    assert out.engine == "builtin" and rule in out.found


def test_assignments_urls_and_private_keys() -> None:
    text = (
        'password = "hunter2hunter"\napi_key: abcdef123456\n'
        "url https://owner:s3cretpass@example.invalid/x\n"
        "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----\n"
    )
    out = scrub(text, None)
    for gone in ("hunter2hunter", "abcdef123456", "s3cretpass", "AAAA"):
        assert gone not in out.text
    assert "owner" not in out.text and "example.invalid" in out.text


def test_plain_text_is_left_alone() -> None:
    text = "Kp = 2.5 made the ratio oscillate; see ADR-0101 and EQ-01."
    assert scrub(text, None).text == text


def _fake_gitleaks(tmp_path: Path, findings: object) -> str:
    from c5t.core.tests.fixture_tools import python_tool

    body = (
        "import sys, json, pathlib\nsys.stdin.read()\n"
        "p = pathlib.Path(sys.argv[sys.argv.index('--report-path') + 1])\n"
        f"p.write_text({json.dumps(findings)!r})"
    )
    return str(python_tool(tmp_path / "gitleaks", body))


def test_gitleaks_findings_are_removed_too(tmp_path: Path) -> None:
    exe = _fake_gitleaks(tmp_path, [{"RuleID": "custom-rule", "Secret": "ZZZ-internal-XYZ"}])
    out = scrub("token ZZZ-internal-XYZ in the log", exe)
    assert "ZZZ-internal-XYZ" not in out.text and "[REDACTED:custom-rule]" in out.text
    assert out.engine == "gitleaks+builtin"


def test_broken_gitleaks_falls_back_to_builtin(tmp_path: Path) -> None:
    assert scrub("x", str(tmp_path / "missing")).engine == "builtin"
    exe = _fake_gitleaks(tmp_path, {"not": "a list"})
    assert scrub("ghp_" + "a" * 36, exe).engine == "builtin"
