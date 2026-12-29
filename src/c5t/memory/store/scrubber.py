"""Removes secrets from text before it goes into a prompt, a handoff envelope or memory.

Uses gitleaks (`gitleaks stdin`, open source) when it is installed, and always runs its own
patterns too (keys, tokens, private keys, passwords in assignments, URLs with a password), so
a missing gitleaks never means unscrubbed text. Each secret becomes [REDACTED:<rule>].
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

PATTERNS = (
    (
        "private-key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    ),
    (
        "github-token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    ),
    ("openai-key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("url-password", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)[\"']?"
            r"\s*[:=]\s*(?P<s>[\"']?[^\s\"',;]{6,}[\"']?)"
        ),
    ),
)
GITLEAKS_TIMEOUT_S = 30


@dataclass(frozen=True)
class Scrubbed:
    text: str
    found: tuple[str, ...]  # rule names, one per secret removed
    engine: str  # "builtin" or "gitleaks+builtin"


def _builtin(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    for rule, pattern in PATTERNS:

        def repl(m: re.Match[str], rule: str = rule) -> str:
            found.append(rule)
            if "s" in m.re.groupindex:  # keep the name, drop only the value
                start, end = m.span("s")
                return (
                    m.group(0)[: start - m.start()]
                    + f"[REDACTED:{rule}]"
                    + m.group(0)[end - m.start() :]
                )
            return f"[REDACTED:{rule}]"

        text = pattern.sub(repl, text)
    return text, found


def _gitleaks_secrets(text: str, exe: str) -> list[tuple[str, str]] | None:
    """(rule, secret) pairs gitleaks found; None when it couldn't run."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        argv = [
            exe,
            "stdin",
            "--no-banner",
            "--report-format",
            "json",
            "--report-path",
            str(report),
        ]
        try:
            subprocess.run(  # noqa: S603 - fixed argv, no shell
                argv,
                input=text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=GITLEAKS_TIMEOUT_S,
                check=False,
            )
            findings = json.loads(report.read_text("utf-8")) if report.is_file() else None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return None
    if not isinstance(findings, list):
        return None
    out = []
    for item in findings:
        if isinstance(item, dict) and item.get("Secret"):
            out.append((str(item.get("RuleID") or "gitleaks"), str(item["Secret"])))
    return out


def scrub(text: str, gitleaks: str | None = "auto") -> Scrubbed:
    """gitleaks: "auto" finds it on PATH, a path uses that file, None skips it."""
    exe = shutil.which("gitleaks") if gitleaks == "auto" else gitleaks
    found: list[str] = []
    engine = "builtin"
    if exe:
        pairs = _gitleaks_secrets(text, exe)
        if pairs is not None:
            engine = "gitleaks+builtin"
            for rule, secret in sorted(pairs, key=lambda p: -len(p[1])):
                if secret in text:
                    text = text.replace(secret, f"[REDACTED:{rule}]")
                    found.append(rule)
    text, more = _builtin(text)
    return Scrubbed(text, tuple(found + more), engine)
