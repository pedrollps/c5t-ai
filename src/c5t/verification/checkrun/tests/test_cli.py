"""Tests c5t-check: picks the pack's command, passes its verdict on, exits 0/1/2/3."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.verification.checkrun import cli, table

FAKE = '''"""A stand-in pack: prints what its input asks for."""
import json, sys
args = sys.argv[1:]
data = json.loads(sys.stdin.read() if args[-1] == "-" else open(args[-1]).read())
if data.get("garbage"):
    print("not json")
else:
    print(json.dumps(data["result"]))
sys.exit(data.get("rc", 0))
'''

PC = '''"""A stand-in for the PC packs' c5t-check."""
import sys


def main():
    print("pc", sys.argv[1:])
    return 1
'''


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "fakepack.py").write_text(FAKE)
    (tmp_path / "fakepc.py").write_text(PC)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(tmp_path), *sys.path]))
    monkeypatch.setattr(table, "PACKS", (("fakepack", ("check",), ("x.one",)),))
    return tmp_path


def _run(fake: Path, data: dict, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict | None]:
    path = fake / "in.json"
    path.write_text(json.dumps(data))
    code = cli.main(["x.one", "--input", str(path)])
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip() else None)


@pytest.mark.parametrize(
    ("status", "code"),
    [("PASS", 0), ("FAIL", 1), ("INDETERMINATE", 3), ("SKIPPED", 3)],
)
def test_exit_code_follows_the_verdict(fake, capsys, status, code) -> None:
    got, result = _run(fake, {"result": {"status": status, "value": 1}}, capsys)
    assert got == code
    assert result["status"] == status and result["value"] == 1
    assert result["tool_version"].startswith("c5t")


def test_pack_tool_version_is_kept(fake, capsys) -> None:
    _, result = _run(fake, {"result": {"status": "PASS", "tool_version": "pack 1"}}, capsys)
    assert result["tool_version"] == "pack 1"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        ({"result": {}, "rc": 2}, 2),
        ({"result": {}, "rc": 1}, 3),
        ({"garbage": True}, 3),
        ({"result": [1]}, 3),
    ],
)
def test_no_result_is_no_verdict_or_usage(fake, capsys, data, code) -> None:
    assert _run(fake, data, capsys)[0] == code


def test_unknown_id_without_the_pc_packs_is_usage(fake, capsys, monkeypatch) -> None:
    monkeypatch.setattr(table, "FALLBACK", "no_such_module.cli:main")
    assert cli.main(["control.cbf", "--input", "-"]) == 2
    assert "unknown check" in capsys.readouterr().err
    monkeypatch.setattr(table, "FALLBACK", "no_such_package.sub.cli:main")
    assert cli.main(["control.cbf", "--input", "-"]) == 2


def test_unknown_id_goes_to_the_pc_packs(fake, capfd, monkeypatch) -> None:
    monkeypatch.setattr(table, "FALLBACK", "fakepc:main")
    assert cli.main(["control.cbf", "--input", "a.json"]) == 1
    assert "pc ['control.cbf', '--input', 'a.json']" in capfd.readouterr().out


def test_list_and_help(capsys) -> None:
    assert cli.main(["--list"]) == 0
    listed = capsys.readouterr().out.split()
    assert "data.hash" in listed and "writing.prose" in listed and listed == sorted(listed)
    assert cli.main(["--help"]) == 0
    assert cli.main([]) == 2


def test_every_id_has_one_owner() -> None:
    ids = table.known()
    assert len(ids) == len(set(ids))
    assert table.command("data.hash") == ("c5t.verification.packs.data.cli", ())
    assert table.command("control.cbf") is None


def test_stdin_input_through_the_module(fake) -> None:
    payload = json.dumps({"result": {"status": "FAIL"}})
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from c5t.verification.checkrun import cli, table; "
            "table.PACKS = (('fakepack', ('check',), ('x.one',)),); sys.exit(cli.main())",
            "x.one",
            "--input",
            "-",
        ],
        input=payload.encode(),
        capture_output=True,
        check=False,
    )
    assert done.returncode == 1, done.stderr
    assert json.loads(done.stdout)["status"] == "FAIL"


def test_model_checks_have_one_local_owner():
    expected = {
        "model.energy_balance",
        "model.paths_agree",
        "model.reference",
        "model.requirements",
        "model.units",
    }
    assert {key for key in table.known() if key.startswith("model.")} == expected
    assert all(table.command(key) == table.command("model.reference") for key in expected)
