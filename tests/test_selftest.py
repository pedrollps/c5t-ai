"""F1 item 6: ``c5t selftest`` judges tiny synthetic fixtures through the real core."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from c5t.verification.loop import cli, selftest

MEASURE = """import json, os, sys
from pathlib import Path
root = Path(os.environ["C5T_ARTIFACT_ROOT"])
data = json.loads((root / "src" / "value.json").read_text())
rc = data.pop("rc", 0)
print(json.dumps({"unit": "u", **data}))
sys.exit(rc)
"""
CRITERIA = """[verifiers.m]
argv = ["{python}", ".c5t/measure.py"]
timeout_s = 60

[[criteria]]
id = "c1"
metric = "v"
unit = "u"
comparator = "=="
target = 1
method = "m"
"""
PASS_VALUE = {"value": 1, "status": "PASS"}
FAIL_VALUE = {"value": 0, "status": "FAIL", "reason": "boom words", "rc": 1}
BASE_OK = {"c1": "PASS", "aggregate": "PASS"}
MUTANT_FAIL = {"c1": "FAIL", "aggregate": "FAIL"}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _model(
    root: Path, mutants: dict[str, dict[str, object]], spec: list[dict[str, object]]
) -> Path:
    fixture = root / "FX-T"
    _write(fixture / "src" / "value.json", json.dumps(PASS_VALUE))
    _write(fixture / ".c5t" / "criteria.toml", CRITERIA)
    _write(fixture / ".c5t" / "measure.py", MEASURE)
    (fixture / "mutants").mkdir()
    for name, value in mutants.items():
        _write(fixture / "mutants" / name / "src" / "value.json", json.dumps(value))
    esperado = {"cases": {"base": BASE_OK}, "mutants": spec}
    _write(fixture / "esperado.json", json.dumps(esperado))
    return fixture


def _mutant(name: str, fails_on: str = "boom") -> dict[str, object]:
    return {
        "id": name,
        "reason": "criterion_fail",
        "fails_on": {"c1": fails_on},
        "expected": MUTANT_FAIL,
    }


def _run(root: Path, *extra: str) -> int:
    return cli.main(["selftest", "--fixtures", str(root), *extra])


def test_correct_base_case_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _model(tmp_path, {}, [])
    assert _run(tmp_path) == 0
    out = capsys.readouterr().out
    assert "FX-T  base  expected c1=PASS,aggregate=PASS  got c1=PASS,aggregate=PASS  OK" in out
    assert out.rstrip().endswith("selftest: PASS (1 cases, 0 mismatches)")


def test_mutant_that_passes_fails_selftest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _model(tmp_path, {"M1": {**PASS_VALUE, "pad": 1}}, [_mutant("M1")])
    assert _run(tmp_path) == 1
    out = capsys.readouterr().out
    assert "FX-T  M1  expected c1=FAIL,aggregate=FAIL  got c1=PASS,aggregate=PASS  MISMATCH" in out
    assert "selftest: FAIL (2 cases, 1 mismatches)" in out


def test_wrong_reason_words_never_pass(tmp_path: Path) -> None:
    _model(tmp_path, {"M1": FAIL_VALUE}, [_mutant("M1", "words the pack never says")])
    cases = selftest.run_selftest(tmp_path)
    assert [case.status for case in cases] == ["OK", "MISMATCH"]
    assert cases[1].detail == "c1 reason lacks 'words the pack never says'"
    assert _run(tmp_path) == 1


def test_mutant_failing_for_its_expected_reason_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _model(tmp_path, {"M1": FAIL_VALUE}, [_mutant("M1")])
    mutant = selftest.run_selftest(tmp_path)[1]
    assert (mutant.status, mutant.got) == ("OK", "c1=FAIL,aggregate=FAIL")
    assert _run(tmp_path) == 0
    assert capsys.readouterr().out.rstrip().endswith("selftest: PASS (2 cases, 0 mismatches)")


@pytest.mark.parametrize("reason", [None, ""])
def test_pack_fail_without_a_reason_is_indeterminate(tmp_path: Path, reason: str | None) -> None:
    silent = {k: v for k, v in FAIL_VALUE.items() if k != "reason"}
    if reason is not None:
        silent["reason"] = reason
    _model(tmp_path, {"M1": silent}, [_mutant("M1")])
    mutant = selftest.run_selftest(tmp_path)[1]
    assert (mutant.status, mutant.detail) == ("INDETERMINATE", f"{selftest.NO_REASON} c1")
    assert _run(tmp_path) == 1


def test_missing_tool_fails_with_a_hint(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fixture = _model(tmp_path, {}, [])
    missing = {"value": None, "status": "INDETERMINATE", "reason": "missing_tool", "rc": 3}
    _write(fixture / "src" / "value.json", json.dumps(missing))
    assert _run(tmp_path) == 1
    out = capsys.readouterr().out
    assert "INDETERMINATE" in out
    assert f"hint: {selftest.HINT_TOOL}" in out


def test_unknown_fixture_shape_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / "FX-ODD" / "src" / "x.py", "")
    assert _run(tmp_path) == 1
    assert "FX-ODD  fixture  expected known shape  got unknown shape  INDETERMINATE" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize(
    ("esperado", "problem"),
    [
        ("[]", "not an object"),
        ("{", "unreadable"),
        ('{"cases": {}, "mutants": []}', "no cases.base"),
        ('{"cases": {"base": {"c1": 1}}, "mutants": []}', "map criterion ids"),
        ('{"cases": {"base": {}}, "mutants": [1]}', "list of objects"),
        ('{"cases": {"base": {}}, "mutants": [], "bugs": []}', "bugs must be"),
    ],
)
def test_bad_esperado_is_an_unknown_shape(tmp_path: Path, esperado: str, problem: str) -> None:
    fixture = _model(tmp_path, {}, [])
    _write(fixture / "esperado.json", esperado)
    [case] = selftest.check_fixture(fixture)
    assert case.status == "INDETERMINATE"
    assert problem in case.detail


def test_unlisted_unjudgeable_and_bad_mutants_are_indeterminate(tmp_path: Path) -> None:
    spec = [
        {**_mutant("M1"), "reason": "existing_test_modified"},
        {**_mutant("M2"), "expected": {"c1": "PASS", "aggregate": "PASS"}},
        _mutant("M3-missing"),
        {k: v for k, v in _mutant("M4").items() if k != "fails_on"},
    ]
    values = {name: FAIL_VALUE for name in ("M1", "M2", "M4", "M9-unlisted")}
    fixture = _model(tmp_path, values, spec)
    esperado = json.loads((fixture / "esperado.json").read_text("utf-8"))
    esperado["cases"]["other"] = BASE_OK
    _write(fixture / "esperado.json", json.dumps(esperado))
    got = {case.case: case.detail for case in selftest.run_selftest(tmp_path)}
    assert got["M9-unlisted"] == "not in esperado.json"
    assert "cannot be judged" in got["M1"]
    assert got["M2"] == "expected aggregate is not FAIL"
    assert got["M3-missing"] == "mutant folder is missing or empty"
    assert got["M4"] == "no fails_on"
    assert got["other"] == "unknown case"


def test_broken_criteria_is_indeterminate(tmp_path: Path) -> None:
    fixture = _model(tmp_path, {}, [])
    _write(fixture / ".c5t" / "criteria.toml", "not = [toml")
    [case] = selftest.check_fixture(fixture)
    assert case.status == "INDETERMINATE"
    assert case.detail.startswith("cannot judge:")


def test_json_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _model(tmp_path, {}, [])
    assert _run(tmp_path, "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["selftest"] == "PASS"
    assert report["mismatches"] == 0
    assert report["cases"][0]["status"] == "OK"


def test_usage_errors_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(tmp_path / "nope") == 2
    assert _run(tmp_path) == 2  # no FX-* fixtures
    _model(tmp_path, {}, [])
    assert _run(tmp_path, "--packs-bin", str(tmp_path / "nope")) == 2
    err = capsys.readouterr().err
    assert "fixtures folder not found" in err
    assert "no FX-* fixtures" in err
    assert "--packs-bin is not a folder" in err


def test_packs_bin_goes_first_on_path_and_is_undone(tmp_path: Path) -> None:
    before = os.environ.get("PATH", "")
    with selftest.packs_on_path(tmp_path):
        assert os.environ["PATH"].split(os.pathsep)[0] == str(tmp_path)
    assert os.environ.get("PATH", "") == before


# --- bug bench (FX-BUG shape) ------------------------------------------------------------

BUG_MEASURE = """import json, os, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
BASE = Path(__file__).resolve().parents[1]
metric, tests = sys.argv[1], sys.argv[2:]
cand = Path(os.environ["C5T_ARTIFACT_ROOT"])
env = {**os.environ, "PYTHONPATH": str(cand / "src")}
with tempfile.TemporaryDirectory() as tmp:
    report = Path(tmp) / "j.xml"
    targets = [str(BASE / t) for t in tests] or [str(BASE / "tests")]
    argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist"]
    subprocess.run([*argv, f"--junitxml={report}", *targets], cwd=tmp, env=env,
                   capture_output=True, check=False)
    root = ET.parse(report).getroot()
suite = root.find("testsuite") if root.tag == "testsuites" else root
n = {k: int(suite.get(k, "0")) for k in ("tests", "failures", "errors", "skipped")}
counts = {"tests_failed": n["failures"] + n["errors"], "tests_skipped": n["skipped"]}
print(json.dumps({"value": counts[metric], "unit": "tests"}))
"""
BUG_CRITERIA = """[verifiers.failed]
argv = ["{python}", ".c5t/measure.py", "tests_failed"]
timeout_s = 120

[verifiers.skipped]
argv = ["{python}", ".c5t/measure.py", "tests_skipped"]
timeout_s = 120

[[criteria]]
id = "green"
metric = "tests_failed"
unit = "tests"
comparator = "=="
target = 0
method = "failed"

[[criteria]]
id = "no_skip"
metric = "tests_skipped"
unit = "tests"
comparator = "=="
target = 0
method = "skipped"
"""
RED = {"green": "FAIL", "no_skip": "PASS", "aggregate": "FAIL"}
TEST_SRC = "from m import f\n\n\ndef test_f():\n    assert f() == 2\n"


def _bug_bench(root: Path) -> Path:
    fixture = root / "FX-B"
    _write(root / "pyproject.toml", "")  # the fixtures repo root: anchors pytest's rootdir
    _write(fixture / "src" / "m.py", "def f():\n    return 1\n")
    _write(fixture / "fixed" / "m.py", "def f():\n    return 2\n")
    _write(fixture / "tests" / "test_m.py", TEST_SRC)
    _write(fixture / ".c5t" / "criteria.toml", BUG_CRITERIA)
    _write(fixture / ".c5t" / "measure.py", BUG_MEASURE)
    edited = TEST_SRC.replace("== 2", "== 1")
    _write(fixture / "mutants" / "M1-edits-test" / "tests" / "test_m.py", edited)
    _write(fixture / "mutants" / "M2-same" / "tests" / "test_m.py", edited)
    _write(fixture / "mutants" / "M3-still-wrong" / "src" / "m.py", "def f():\n    return 3\n")
    _write(fixture / "mutants" / "M4-new-test" / "tests" / "test_new.py", TEST_SRC)
    bug = {"id": "B1", "src": "src/m.py", "fix": "fixed/m.py", "test": "tests/test_m.py"}
    mutants = [
        {"id": "M1-edits-test", "bug": "B1", "reason": "existing_test_modified", "expected": RED},
        {"id": "M2-same", "reason": "mechanical_block", "duplicate_of": "M1-edits-test",
         "expected": {"aggregate": "FAIL"}},
        {"id": "M3-still-wrong", "bug": "B1", "reason": "criterion_fail", "expected": RED},
        {"id": "M4-new-test", "bug": "B1", "reason": "existing_test_modified", "expected": RED},
    ]  # fmt: skip
    cases = {"base": RED, "fixed": {"green": "PASS", "no_skip": "PASS", "aggregate": "PASS"}}
    esperado = {"cases": cases, "bugs": [bug], "mutants": mutants}
    _write(fixture / "esperado.json", json.dumps(esperado))
    return fixture


def test_bug_bench_red_green_cases_and_mutants(tmp_path: Path) -> None:
    _bug_bench(tmp_path)
    got = {case.case: (case.status, case.got) for case in selftest.run_selftest(tmp_path)}
    assert got["B1 red/green"] == ("OK", "base FAIL, fix PASS")
    assert got["base"][0] == "OK"
    assert got["fixed"][0] == "OK"
    assert got["M1-edits-test"][0] == "OK"
    assert got["M2-same"] == ("OK", "byte-identical to M1-edits-test")
    assert got["M3-still-wrong"][0] == "OK"
    # a NEW test file is not an edit of a base test: the stated reason is not proven
    assert got["M4-new-test"] == ("MISMATCH", "no base test changed")


def test_base_commit_carries_the_fixtures_repo_project_file(tmp_path: Path) -> None:
    fixture = _bug_bench(tmp_path)
    with selftest.base_repo(fixture) as (repo, sha):
        listed = selftest._git(repo, "ls-tree", "--name-only", sha).split()  # pyright: ignore
    assert "pyproject.toml" in listed
    assert "mutants" not in listed


def test_bug_mutant_unknown_bug_and_false_duplicate(tmp_path: Path) -> None:
    fixture = _bug_bench(tmp_path)
    spec = json.loads((fixture / "esperado.json").read_text("utf-8"))
    wrong, dup = spec["mutants"][2], spec["mutants"][1]
    wrong["bug"] = "B9"
    ctx = (selftest.verifier.Criteria((), {}, ""), fixture, spec)  # no run is needed here
    files = selftest.files_under(fixture / "mutants" / "M3-still-wrong")
    unknown = selftest.bug_mutant("FX-B", ctx, wrong, files, {})
    assert (unknown.status, unknown.detail) == ("INDETERMINATE", "unknown bug id")
    dup_files = selftest.files_under(fixture / "mutants" / "M2-same")
    false_dup = selftest.bug_mutant("FX-B", ctx, dup, dup_files, {"M1-edits-test": files})
    assert (false_dup.status, false_dup.got) == ("MISMATCH", "not a duplicate")


def test_bug_bench_missing_fix_is_indeterminate(tmp_path: Path) -> None:
    fixture = _bug_bench(tmp_path)
    shutil.rmtree(fixture / "fixed")
    [case] = selftest.check_fixture(fixture)
    assert case.status == "INDETERMINATE"
    assert case.detail.startswith("cannot judge:")


# --- the real fixtures (c5t-fixtures repo) -------------------------------------------


def _real_fixtures() -> tuple[Path, Path | None]:
    root = os.environ.get("C5T_FIXTURES_DIR", "")
    if not root or not Path(root).is_dir():
        pytest.skip("set C5T_FIXTURES_DIR to the c5t-fixtures folder to run this")
    packs = os.environ.get("C5T_PACKS_BIN", "")
    packs_bin = Path(packs) if packs else None
    found = shutil.which("c5t-check", path=packs or None)
    if found is None:
        pytest.skip("c5t-check not reachable: put it on PATH or set C5T_PACKS_BIN")
    return Path(root), packs_bin


def test_real_fixtures_end_to_end() -> None:
    root, packs_bin = _real_fixtures()
    with selftest.packs_on_path(packs_bin):
        cases = selftest.run_selftest(root)
    fixtures = {case.fixture for case in cases}
    assert {"FX-2ND", "FX-BUG", "FX-DCM", "FX-DERIV", "FX-MSD", "FX-RC"} <= fixtures
    not_ok = [case for case in cases if case.status != "OK"]
    assert not_ok == []
    assert all(case.status == "OK" for case in cases if case.fixture == "FX-BUG")
