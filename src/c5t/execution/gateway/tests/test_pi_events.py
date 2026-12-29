"""Tests for reading `pi --mode json` output, using a stream recorded from real Pi 1.11.0."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from c5t.execution.gateway import pi_events
from c5t.execution.gateway.config import CommandEntry
from c5t.execution.gateway.workers import CliLauncher

REAL = (Path(__file__).parent / "fixtures" / "pi-mode-json.jsonl").read_text("utf-8")


def test_real_stream_gives_answer_model_and_summed_tokens() -> None:
    run = pi_events.read(REAL)
    assert run.answer == "done" and run.model == "fake/fake-1" and run.error == ""
    assert run.usage["input_tokens"] == 100  # two responses of 50 each
    assert run.usage["output_tokens"] == 10 and run.usage["source"] == "cli"


def test_error_stop_and_garbage() -> None:
    message = {
        "role": "assistant",
        "content": [],
        "stopReason": "error",
        "errorMessage": "401 Unauthorized",
    }
    stream = "not json\n[1]\n" + json.dumps({"type": "message_end", "message": message})
    run = pi_events.read(stream)
    assert run.error == "401 Unauthorized" and run.answer == ""
    assert run.usage["source"] == "none"


def _launcher(tmp_path: Path, stdout_file: Path) -> CliLauncher:
    script = f"import sys; sys.stdout.write(open({str(stdout_file)!r}).read())"
    entry = CommandEntry("pi", (sys.executable, "-c", script, "{prompt}"), output="pi-json")
    return CliLauncher(entry, tmp_path, 5)


def test_launcher_reads_pi_json(tmp_path: Path) -> None:
    fixture = tmp_path / "out.jsonl"
    fixture.write_text(REAL)
    run = _launcher(tmp_path, fixture).run("m", "x")
    assert run.ok and run.text == "done" and run.model_reported == "fake/fake-1"
    assert run.usage is not None and run.usage["input_tokens"] == 100


def test_launcher_without_events_is_not_ok(tmp_path: Path) -> None:
    fixture = tmp_path / "out.txt"
    fixture.write_text("plain text, not json mode")
    run = _launcher(tmp_path, fixture).run("m", "x")
    assert not run.ok and run.error == "pi wrote no JSON events"
