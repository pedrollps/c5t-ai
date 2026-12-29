"""Tests for the firmware command line: one JSON object, exit codes."""

import json

from c5t.verification.packs.firmware.cli import main
from c5t.verification.packs.firmware.tests.conftest import FX_RC, copy_sources, needs_cc


@needs_cc
def test_cli_prints_one_json_object_and_exits_0(tmp_path, capsys):
    copy_sources(tmp_path)  # tmp_path/c
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({**FX_RC, "source_dir": "c", "signals": ["step"]}), "utf-8")
    assert main(["firmware.back_to_back", "--input", str(inp)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS"
    assert set(out) == {"value", "unit", "status", "evidence", "reason"}


def test_cli_fail_still_exits_0(tmp_path, capsys):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"design": {}}), "utf-8")
    assert main(["firmware.back_to_back", "--input", str(inp)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_cli_usage_errors_exit_2(tmp_path, capsys):
    assert main(["firmware.nope", "--input", "-"]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2]", "utf-8")
    assert main(["firmware.back_to_back", "--input", str(bad)]) == 2
    assert main(["firmware.back_to_back", "--input", str(tmp_path / "missing.json")]) == 2
    capsys.readouterr()
