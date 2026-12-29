"""Tests for the gateway's records in the shared c5t.call.v1 format and the git HEAD helper."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from c5t.core import call_schema
from c5t.execution.gateway.receipts import (
    GENESIS,
    ReceiptLog,
    decision_record,
    git_commit,
    proxy_record,
)
from c5t.execution.gateway.routing import Decision
from c5t.execution.gateway.workers import RunResult


def _decision(**kw) -> Decision:
    base = {"kind": "worker", "model": "m", "source": "router", "confidence": 0.9}
    return Decision(**{**base, **kw})


def _turn(run: RunResult | None, decision: Decision | None = None, kind: str = "turn") -> dict:
    return decision_record(
        kind,
        decision or _decision(),
        agent="pi" if run else "router",
        request_sha256="b" * 64,
        response_sha256="c" * 64 if run else None,
        answer=None,
        run=run,
        router_model="tev1-4b",
    )


def test_records_pass_the_shared_schema(tmp_path: Path) -> None:
    path = tmp_path / "r" / "calls.jsonl"
    log = ReceiptLog(path)
    first = log.append(_turn(RunResult("hi", 0, 5)))
    assert first["prev_sha256"] == GENESIS
    log.append(_turn(None, kind="route"))
    log.append(
        proxy_record(
            model="tev1-4b",
            request_sha256="d" * 64,
            response_sha256=None,
            http_status=0,
            error="upstream_down: ConnectError",
            latency_ms=1,
            usage_counts={
                "input_tokens": None,
                "cached_input_tokens": None,
                "output_tokens": None,
                "reasoning_tokens": None,
                "source": "none",
            },
        )
    )
    assert call_schema.check_file(path) == []


@pytest.mark.parametrize(
    ("run", "status"),
    [
        (RunResult("ok", 0, 1), "OK"),
        (RunResult("", 3, 1, error="exit 3"), "FAILED"),
        (RunResult("", None, 1, timed_out=True, error="timeout"), "TIMED_OUT"),
    ],
)
def test_status_words_match_the_judge(run: RunResult, status: str) -> None:
    rec = _turn(run)
    assert rec["status"] == status
    assert rec["detail"]["worker"]["adapter"] == "pi"


def test_roles() -> None:
    assert _turn(RunResult("x", 0, 1))["role"] == "author"
    assert _turn(None, kind="route")["role"] == "router"
    helper = _decision(kind="helper", source="helper", helper="cloud")
    assert _turn(RunResult("x", 0, 1), helper)["role"] == "helper"
    review = _decision(source="review")
    assert _turn(RunResult("x", 0, 1), review)["role"] == "reviewer"


def test_proxy_error_from_http_status() -> None:
    rec = proxy_record(
        model="tev1-4b",
        request_sha256="d" * 64,
        response_sha256="e" * 64,
        http_status=500,
        error="",
        latency_ms=3,
        usage_counts=_turn(None)["usage"],
    )
    assert rec["status"] == "FAILED" and rec["error"] == "upstream_http_500"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_commit(tmp_path: Path) -> None:
    assert git_commit(tmp_path) is None
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "PATH": "/usr/bin:/bin",
    }
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, env=env)  # noqa: S607
    sha = git_commit(tmp_path)
    assert sha is not None and len(sha) == 40
