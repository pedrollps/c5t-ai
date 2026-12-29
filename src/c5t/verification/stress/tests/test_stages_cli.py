"""Tests for the stage order, the overall verdict and the command line."""

import json

from c5t.verification.stress.cli import main
from c5t.verification.stress.run import CaseResult
from c5t.verification.stress.stages import PROFILES, overall, run_all
from c5t.verification.stress.tests.conftest import case
from c5t.verification.stress.verdict import Status


def _r(stage, outcome):
    return CaseResult(f"{stage}.x", stage, outcome, "")


def test_overall_rules():
    every = [_r(s, Status.PASS) for s in PROFILES["quick"]]
    assert overall(every, "quick") is Status.PASS
    assert overall(every[:-1], "quick") is Status.INDETERMINATE
    assert overall([*every, _r("selftest", Status.SKIPPED)], "quick") is Status.INDETERMINATE
    assert overall([*every, _r("mutant", Status.FAIL)], "quick") is Status.FAIL


def test_failed_selftest_stops_run(tmp_path):
    cases = [case(["x"], stage="selftest", id="s"), case(["x"], stage="mutant", id="m")]
    seen = []

    def fake(c, root):
        seen.append(c.id)
        return CaseResult(c.id, c.stage, Status.FAIL, "")

    run_all(cases, tmp_path, "quick", runner=fake)
    assert seen == ["s"]


def test_cli_end_to_end(tmp_path):
    tool = tmp_path / "t.py"
    tool.write_text('import json\nprint(json.dumps({"status": "FAIL", "reason": "sign"}))\n')
    cases = tmp_path / "cases"
    cases.mkdir()
    body = "".join(
        f'[[case]]\nid = "{s}"\nstage = "{s}"\ncmd = ["{{python}}", "{{root}}/t.py"]\n'
        f'expect = ["FAIL"]\n' + ("repeat = 2\n" if s == "repeat" else "")
        for s in PROFILES["quick"]
        if s != "plumbing"
    )
    body += (
        '[[case]]\nid = "p"\nstage = "plumbing"\ncmd = ["{python}", "{root}/t.py"]\n'
        'expect = ["INDETERMINATE"]\n'
    )
    (cases / "a.toml").write_text(body)
    out = tmp_path / "out"
    code = main(["--cases", str(cases), "--root", str(tmp_path), "--out", str(out)])
    data = json.loads((out / "report.json").read_text("utf-8"))
    assert code == 1  # the plumbing case got FAIL, not INDETERMINATE
    assert data["verdict"] == "FAIL"
    assert "p | plumbing | FAIL" in (out / "report.md").read_text("utf-8")


def test_cli_bad_cases_exit_2(tmp_path, capsys):
    (tmp_path / "bad.toml").write_text('[[case]]\nid = "a"\n')
    assert main(["--cases", str(tmp_path)]) == 2
    assert "case a" in capsys.readouterr().out


def test_cli_false_pass_in_report(tmp_path):
    tool = tmp_path / "t.py"
    tool.write_text('import json\nprint(json.dumps({"status": "PASS"}))\n')
    (tmp_path / "c.toml").write_text(
        '[[case]]\nid = "k"\nstage = "known_bad"\ncmd = ["{python}", "{root}/t.py"]\n'
        'expect = ["FAIL"]\n'
    )
    out = tmp_path / "out"
    assert main(["--cases", str(tmp_path), "--root", str(tmp_path), "--out", str(out)]) == 1
    assert "False PASS" in (out / "report.md").read_text("utf-8")
