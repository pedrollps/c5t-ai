"""Tests for the parts added with the catalogs: call, inline input, PYTHONPATH, needs, meta."""

import json
import sys

from c5t.verification.stress.call import main as call_main
from c5t.verification.stress.cases import load_cases
from c5t.verification.stress.meta import FAKE, eligible, run_meta
from c5t.verification.stress.needs import probe
from c5t.verification.stress.run import run_case
from c5t.verification.stress.tests.conftest import case
from c5t.verification.stress.verdict import Status, parse_status

PY = sys.executable


def write_pack(root):
    pkg = root / "pack" / "src" / "toypack"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Toy pack."""\n')
    (pkg / "cli.py").write_text(
        '"""Toy CLI."""\nimport json, sys\n\n\ndef main(argv=None):\n'
        "    data = json.load(open(argv[1]))\n"
        "    print(json.dumps({'status': data['give'], 'reason': data.get('why', '')},"
        " indent=1))\n    return 0\n"
    )


def test_call_runs_a_main(tmp_path, monkeypatch, capsys):
    (tmp_path / "noargs.py").write_text(
        "import sys\n\n\ndef main():\n    print(sys.argv[1:])\n    return 0\n\n\n"
        "def main2(argv):\n    return len(argv)\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    assert call_main(["noargs:main", "x"]) == 0
    assert "['x']" in capsys.readouterr().out
    assert call_main(["noargs:main2", "a", "b"]) == 2
    assert call_main(["nothing"]) == 2


def test_inline_input_and_pythonpath(tmp_path):
    write_pack(tmp_path)
    c = case(
        [PY, "-m", "c5t.verification.stress.call", "toypack.cli:main", "--input", "{input}"],
        expect=("FAIL",),
        pythonpath=("pack/src",),
        input={"give": "FAIL", "why": "at {root}"},
        reason_has=str(tmp_path),
    )
    res = run_case(c, tmp_path)
    assert res.outcome is Status.PASS, res.detail


def test_relative_root_is_resolved(tmp_path, monkeypatch):
    write_pack(tmp_path)
    monkeypatch.chdir(tmp_path)
    c = case(
        [PY, "-m", "c5t.verification.stress.call", "toypack.cli:main", "--input", "{input}"],
        expect=("PASS",),
        pythonpath=("pack/src",),
        input={"give": "PASS"},
    )
    assert run_case(c, tmp_path.relative_to(tmp_path)).outcome is Status.PASS


def test_indented_json_verdict():
    out = "log line\n" + json.dumps({"status": "SKIPPED", "reason": "x"}, indent=1) + "\n"
    status, payload = parse_status(out)
    assert status is Status.SKIPPED and payload["reason"] == "x"
    assert parse_status("{\n broken\n") == (None, None)


def test_module_need_must_import(tmp_path, monkeypatch):
    (tmp_path / "brokenmod.py").write_text("raise ImportError('broken on purpose')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert probe("module:json")
    assert not probe("module:brokenmod")
    assert not probe("module:no_such_module_here")


def test_meta_catches_a_fake_and_lists_misses(tmp_path):
    good = case([PY, "-c", "print(1)"], expect=("FAIL",), id="a", tool="t")
    lenient = case([PY, "-c", "print(1)"], expect=("FAIL", "PASS"), id="b", tool="t")
    plumbing = case([PY, "-c", "print(1)"], expect=("FAIL",), stage="plumbing", id="c")
    assert eligible([good, lenient, plumbing]) == [good]
    out = run_meta([good], tmp_path)
    assert out["verdict"] == "PASS" and out["tools_that_catch_it"] == ["t"]
    assert FAKE[0] == "{python}"
    assert run_meta([], tmp_path)["verdict"] == "FAIL"


def test_shipped_catalogs_load():
    from pathlib import Path

    cases = load_cases(sorted((Path(__file__).parents[1] / "cases").glob("*.toml")))
    assert len(cases) > 80
    assert {c.tool for c in cases} >= {"data", "writing", "firmware", "model", "field"}
