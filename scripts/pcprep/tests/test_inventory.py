"""The PC check: finds programs and packages, flags old versions, and never changes anything."""

import json
import sys

from c5t_pcprep import cli, inventory


def _fake_program(bin_dir, name, line):
    script = bin_dir / name
    script.write_text(f"#!/bin/sh\necho '{line}'\n")
    script.chmod(0o755)


def test_programs_packages_and_manual_items(tmp_path, monkeypatch):
    # #lizard forgives: one scenario with its fake programs and packages
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_program(bin_dir, "fakepy", "Python 3.10.4")
    _fake_program(bin_dir, "herdr", "herdr 0.9.5")
    _fake_program(bin_dir, "quiet", "ignored")
    monkeypatch.setenv("PATH", str(bin_dir))
    items = [
        {
            "name": "old py",
            "kind": "program",
            "programs": ["fakepy"],
            "version": ["-V"],
            "min": "3.11",
            "approval": "check-only",
            "section": "1",
        },
        {
            "name": "Herdr",
            "kind": "program",
            "programs": ["nope", "herdr"],
            "version": ["-V"],
            "approval": "needs-yes",
            "section": "2",
        },
        {
            "name": "no version",
            "kind": "program",
            "programs": ["quiet"],
            "approval": "check-only",
            "section": "1",
        },
        {
            "name": "gone",
            "kind": "program",
            "programs": ["absent"],
            "approval": "approved",
            "section": "1",
        },
        {
            "name": "libs",
            "kind": "package",
            "packages": ["pytest", "no-such-package-c5t"],
            "approval": "approved",
            "section": "1",
        },
        {
            "name": "model",
            "kind": "manual",
            "note": "look in the folder",
            "approval": "approved",
            "section": "1",
        },
    ]
    rows = {r.name: r for r in inventory.check(items, sys.executable)}
    assert rows["old py"].state == "missing" and "older than 3.11" in rows["old py"].detail
    assert rows["Herdr"].state == "found" and "herdr 0.9.5" in rows["Herdr"].detail
    assert rows["no version"].state == "found"
    assert rows["gone"].state == "missing"
    assert rows["libs"].state == "partly" and "no-such-package-c5t missing" in rows["libs"].detail
    assert rows["model"].state == "look"


def test_bad_python_counts_packages_as_missing():
    assert inventory.package_versions("/no/such/python", ["pytest"]) == {"pytest": None}


def test_version_compare():
    assert inventory.too_old("Python 3.10.2", "3.11")
    assert not inventory.too_old("Python 3.13.1", "3.11")
    assert not inventory.too_old("no number here", "3.11")


def test_built_in_list_and_command(capsys):
    items = inventory.load_items()
    assert {i["approval"] for i in items} == {"approved", "needs-yes", "check-only"}
    assert all(i["kind"] in ("program", "package", "manual") for i in items)
    assert cli.main(["check", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == len(items)
    assert cli.main(["check"]) == 0
    assert "needs your yes" in capsys.readouterr().out
