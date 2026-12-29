"""Tests for the c5t-gateway command line: check-config, route, run, verify."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.core import call_record
from c5t.execution.gateway.cli import main
from c5t.execution.gateway.receipts import ReceiptLog
from c5t.execution.gateway.tests.conftest import config_text


def _config(tmp_path: Path) -> str:
    path = tmp_path / "gateway.toml"
    path.write_text(config_text(), encoding="utf-8")
    return str(path)


def _out(capsys: pytest.CaptureFixture[str]) -> dict:
    return json.loads(capsys.readouterr().out)


def test_check_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check-config", "--config", _config(tmp_path)]) == 0
    summary = _out(capsys)
    assert summary["max_prompt_tokens"] == 64000
    assert summary["worker_command"][-1] == "{prompt}"
    assert summary["worker_command_found"] is True
    assert summary["helpers"] == ["cloud"]


def test_route_falls_back_when_llama_server_is_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["route", "--config", _config(tmp_path), "explain this"]) == 0
    decision = _out(capsys)
    assert decision["source"] == "fallback" and decision["model"] == "small"
    assert decision["reason"].startswith("router_down")


def test_route_review_of(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["route", "--config", _config(tmp_path), "--review-of", "small"]) == 0
    assert _out(capsys)["model"] == "big"


def test_run_one_turn(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    plan = tmp_path / "plan.md"
    plan.write_text("/big write the patch", encoding="utf-8")
    assert main(["run", "--config", _config(tmp_path), "--prompt-file", str(plan)]) == 0
    result = _out(capsys)
    assert result["ok"] is True
    assert result["content"] == "worker big: /big write the patch"
    assert main(["run", "--config", _config(tmp_path), "--prompt", "FAIL"]) == 1


def test_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "calls.jsonl"
    log = ReceiptLog(path)
    record = call_record.build(
        source="gateway", kind="route", agent="router", status="OK", request_sha256="a" * 64
    )
    log.append(record)
    log.append(record)
    assert main(["verify", str(path)]) == 0
    assert _out(capsys)["ok"] is True
    path.write_text(path.read_text("utf-8").replace('"route"', '"turn"', 1))
    assert main(["verify", str(path)]) == 1
    assert main(["verify", str(tmp_path / "missing.jsonl")]) == 1


def test_bad_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("C5T_GATEWAY_CONFIG", raising=False)
    assert main(["check-config"]) == 2
    bad = tmp_path / "bad.toml"
    bad.write_text("[gateway]\n", encoding="utf-8")
    assert main(["check-config", "--config", str(bad)]) == 2


def test_loopback_ignores_proxy_config(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALL_PROXY", "invalid-scheme://unused")
    monkeypatch.setenv("HTTP_PROXY", "invalid-scheme://unused")
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert main(["route", "--config", _config(tmp_path), "explain this"]) == 0
    assert _out(capsys)["source"] == "fallback"
