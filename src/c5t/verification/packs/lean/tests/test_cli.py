"""Tests the command line: JSON in and out, --claim, exit codes and the locks printer."""

import io
import json
import subprocess
import sys

from c5t.verification.packs.lean import cli, registry
from c5t.verification.packs.lean.tests.conftest import edit


def test_check_with_input_file(tmp_path, capsys, project):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"project": "proofs", "claims": ["LEAN-RC-BOUNDED"]}))
    assert cli.check_main(["lean.statements", "--input", str(inp)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS" and out["unit"] == "claims"


def test_check_with_claim_and_stdin(monkeypatch, capsys):
    assert cli.check_main(["lean.statements", "--claim", "LEAN-DCM-LINE"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
    monkeypatch.setattr("sys.stdin", io.StringIO('{"claims": ["LEAN-DCM-STEADY"]}'))
    assert cli.check_main(["lean.statements", "--input", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["value"] == 1.0


def test_usage_errors(tmp_path, monkeypatch):
    assert cli.check_main(["lean.nope", "--claim", "X"]) == 2
    assert cli.check_main(["lean.statements", "--input", str(tmp_path / "none.json")]) == 2
    monkeypatch.setattr("sys.stdin", io.StringIO("[1, 2]"))
    assert cli.check_main(["lean.statements", "--input", "-"]) == 2


def test_locks_printer(capsys, project, registry_copy):
    assert cli.locks_main(["--project", str(project), "--registry", str(registry_copy)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(registry.load(registry_copy))
    assert not any("differs" in line for line in lines)
    edit(project / "C5tProofs/SecondOrder.lean", "(hζ : 0 < ζ)", "(hζ : 0 ≤ ζ)")
    cli.locks_main(["--project", str(project), "--registry", str(registry_copy)])
    changed = [ln.split()[0] for ln in capsys.readouterr().out.splitlines() if "differs" in ln]
    assert changed == ["LEAN-2ND-STABLE"]


def test_locks_printer_error(tmp_path):
    assert cli.locks_main(["--registry", str(tmp_path / "none.toml")]) == 2


def test_module_entry_point():
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "c5t.verification.packs.lean",
            "lean.statements",
            "--claim",
            "LEAN-RC-BOUNDED",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        env={"PYTHONPATH": str(registry.PACKAGE_DIR.parents[3])},
    )
    assert json.loads(out.stdout)["status"] == "PASS"
