"""Swap bench (rule 18): same verdicts on both sides keeps the swap; one difference refuses it."""

import json
import sys

import pytest

from c5t.verification.stress import cli, swap
from c5t.verification.stress.cases import load_cases

TOOL = (
    "import json, os; s = os.environ.get('SWAP_VERDICT', 'PASS'); "
    "print(json.dumps({'status': s, 'reason': 'stand-in tool'}))"
)


@pytest.fixture
def setup(tmp_path):
    cases = tmp_path / "cases"
    cases.mkdir()
    (cases / "demo.toml").write_text(
        "[[case]]\n"
        'id = "demo.one"\nstage = "known_bad"\ntool = "demo"\n'
        f'cmd = ["{{python}}", "-c", {json.dumps(TOOL)}]\n'
        'expect = ["PASS", "FAIL"]\n'
        "[[case]]\n"
        'id = "other.one"\nstage = "known_bad"\ntool = "other"\n'
        'cmd = ["{python}", "-c", "print(\'no verdict\')"]\n'
        'expect = ["PASS"]\n'
    )
    return tmp_path


def _sides(folder, b_verdict, python=None):
    text = '[[side]]\nname = "old"\nenv = { SWAP_VERDICT = "PASS" }\n'
    text += f'[[side]]\nname = "new"\nenv = {{ SWAP_VERDICT = "{b_verdict}" }}\n'
    if python:
        text += f"python = {json.dumps(python)}\n"
    path = folder / "sides.toml"
    path.write_text(text)
    return path


def test_same_verdicts_keep_the_swap(setup):
    cases = load_cases([setup / "cases" / "demo.toml"])[:1]
    out = swap.compare(cases, setup, swap.load_sides(_sides(setup, "PASS", sys.executable)))
    assert out["verdict"] == "PASS" and out["cases"][0] == {
        "case": "demo.one",
        "old": "PASS",
        "new": "PASS",
    }


def test_a_different_verdict_refuses_the_swap(setup):
    cases = load_cases([setup / "cases" / "demo.toml"])[:1]
    out = swap.compare(cases, setup, swap.load_sides(_sides(setup, "FAIL")))
    assert out["verdict"] == "FAIL" and "demo.one" in out["reason"]


def test_no_verdict_or_no_cases_cannot_say(setup):
    cases = load_cases([setup / "cases" / "demo.toml"])
    sides = swap.load_sides(_sides(setup, "PASS"))
    assert swap.compare(cases[1:], setup, sides)["verdict"] == "INDETERMINATE"
    assert swap.compare([], setup, sides)["verdict"] == "INDETERMINATE"


def test_bad_sides_file(tmp_path):
    bad = tmp_path / "s.toml"
    bad.write_text('[[side]]\nname = "only one"\n')
    with pytest.raises(ValueError, match="exactly two"):
        swap.load_sides(bad)


def test_command_line(setup, capsys, monkeypatch):
    monkeypatch.delenv("SWAP_VERDICT", raising=False)
    argv = ["--cases", str(setup / "cases"), "--root", str(setup), "--tool", "demo"]
    assert cli.main([*argv, "--swap", str(_sides(setup, "PASS"))]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "PASS"
    assert cli.main([*argv, "--swap", str(_sides(setup, "FAIL"))]) == 1
    capsys.readouterr()
    (setup / "x.toml").write_text("nothing")
    assert cli.main([*argv, "--swap", str(setup / "x.toml")]) == 2
    assert "SWAP_VERDICT" not in __import__("os").environ
