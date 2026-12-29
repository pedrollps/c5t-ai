"""Self-check for c5t-fixtures (stdlib + pytest only).

Every FX-*/ fixture: the plan 4.0 layout exists, every mutant folder is listed in
esperado.json and every mutant carries an expected FAIL reason. Fixtures with a bug bench
(FX-BUG) also run their own criteria verifier: each bug test is red on the base and green
with the known fix, the whole-suite cases match esperado.json, and each mutant FAILs for
its stated reason. Model fixtures (FX-RC, FX-DCM, ...) run their tests on the base, then
every criterion of the BASE criteria.toml on the base and on each mutant, judged like the
core judges it (c5t/verifier.py evaluate); verdicts must match esperado.json and each
failing criterion's pack reason must contain the words in `fails_on`. This is the seed of
`c5t selftest`. Exit 1 on any mismatch.

Run: python scripts/check_fixtures.py
"""

import json
import operator
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = ("ENUNCIADO.md", "src", "tests", ".c5t/criteria.toml", "esperado.json", "mutants")
REASONS = frozenset({"existing_test_modified", "criterion_fail", "mechanical_block"})
OPS = {"==": operator.eq, "<=": operator.le, ">=": operator.ge}
CRITERIA = ".c5t/criteria.toml"

Files = dict[Path, bytes]


def files_under(folder: Path) -> Files:
    """Relative path -> bytes of every file below folder (bytecode caches skipped)."""
    if not folder.is_dir():
        return {}
    return {
        path.relative_to(folder): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def measure(fixture: Path, overlay: Files, tests: list[str]) -> dict[str, int]:
    """Run the fixture's criteria verifier on a candidate = base src/ + overlay."""
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp)
        shutil.copytree(fixture / "src", candidate / "src")
        for rel, data in overlay.items():
            (candidate / rel).parent.mkdir(parents=True, exist_ok=True)
            (candidate / rel).write_bytes(data)
        env = {**os.environ, "C5T_ARTIFACT_ROOT": str(candidate)}
        argv = [sys.executable, str(fixture / ".c5t" / "measure.py"), "tests_failed", *tests]
        done = subprocess.run(
            argv, env=env, capture_output=True, text=True, check=True, timeout=900
        )
    return json.loads(done.stdout)


def verdicts(criteria: list[dict], counts: dict[str, int]) -> dict[str, str]:
    """Per-criterion verdicts from criteria.toml plus the worst-of aggregate."""
    out = {
        c["id"]: "PASS" if OPS[c["comparator"]](counts[c["metric"]], c["target"]) else "FAIL"
        for c in criteria
    }
    out["aggregate"] = "FAIL" if "FAIL" in out.values() else "PASS"
    return out


def report(label: str, problem: str, errors: list[str]) -> None:
    print(f"{label}: {'OK' if not problem else 'MISMATCH ' + problem}")
    if problem:
        errors.append(f"{label}: {problem}")


def check_bug(fixture: Path, bug: dict, errors: list[str]) -> None:
    red = measure(fixture, {}, [bug["test"]])
    fix = {Path(bug["src"]): (fixture / bug["fix"]).read_bytes()}
    green = measure(fixture, fix, [bug["test"]])
    passed = green["tests_total"] - green["tests_failed"] - green["tests_skipped"]
    label = (
        f"{fixture.name} {bug['id']} red-at-base ({red['tests_failed']}/{red['tests_total']}"
        f" failed) / green-with-fix ({passed}/{green['tests_total']} passed)"
    )
    is_red = red["tests_failed"] > 0
    is_green = passed == green["tests_total"] > 0
    report(label, "" if is_red and is_green else "expected red at base and green with fix", errors)


def check_cases(fixture: Path, spec: dict, criteria: list[dict], errors: list[str]) -> None:
    fixes = {Path(bug["src"]): (fixture / bug["fix"]).read_bytes() for bug in spec["bugs"]}
    for name, overlay in (("base", {}), ("fixed", fixes)):
        got = verdicts(criteria, measure(fixture, overlay, []))
        expected = spec["cases"][name]
        problem = "" if got == expected else f"expected {expected}"
        report(f"{fixture.name} case {name} -> {got}", problem, errors)


def static_problem(mutant: dict, files: Files) -> str:
    """Checks that need no test run: reason, expected FAIL, folder present."""
    if mutant.get("reason") not in REASONS:
        return f"unknown or missing reason {mutant.get('reason')!r}"
    if mutant.get("expected", {}).get("aggregate") != "FAIL":
        return "expected aggregate is not FAIL"
    return "" if files else "mutant folder is missing or empty"


def touches_base_test(fixture: Path, files: Files) -> bool:
    return any(
        rel.parts[0] == "tests"
        and (fixture / rel).is_file()
        and (fixture / rel).read_bytes() != data
        for rel, data in files.items()
    )


def measured_problem(fixture: Path, spec: dict, mutant: dict, files: Files, seen: dict) -> str:
    """Prove the stated reason: identical resubmission, base test edited, or criterion FAIL."""
    reason = mutant["reason"]
    if reason == "mechanical_block":
        same = seen.get(mutant.get("duplicate_of")) == files
        return "" if same else "not byte-identical to an earlier mutant (duplicate_of)"
    if reason == "existing_test_modified" and not touches_base_test(fixture, files):
        return "does not change a test that exists in the base"
    bugs = {bug["id"]: bug for bug in spec["bugs"]}
    criteria = tomllib.loads((fixture / CRITERIA).read_text("utf-8"))["criteria"]
    got = verdicts(criteria, measure(fixture, files, [bugs[mutant["bug"]]["test"]]))
    return "" if got == mutant["expected"] else f"measured {got}, expected {mutant['expected']}"


def judge(criterion: dict, rc: int, stdout: str) -> tuple[str, str]:
    """(verdict, pack reason) the way the core's evaluate() decides it.

    A pack FAIL stays FAIL; a nonzero rc, a non-PASS status, a missing value or a unit that
    differs from the criterion's is INDETERMINATE; otherwise the comparator decides.
    """
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return "INDETERMINATE", "json_invalid"
    reason = str(payload.get("reason") or "")
    if payload.get("status") == "FAIL":
        return "FAIL", reason
    value = payload.get("value")
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if rc or payload.get("status") not in (None, "PASS") or not number:
        return "INDETERMINATE", reason or f"rc={rc}"
    if payload.get("unit") != criterion["unit"]:
        return "INDETERMINATE", f"unit_mismatch: {payload.get('unit')!r}"
    if criterion["comparator"] == "within":
        ok = abs(value - criterion["target"]) <= criterion["tolerance"]
    else:
        ok = OPS[criterion["comparator"]](value, criterion["target"])
    return ("PASS" if ok else "FAIL"), reason


def run_criteria(fixture: Path, overlay: Files) -> dict[str, tuple[str, str]]:
    """Run every BASE criterion on candidate = base src/ + overlay, as the core would."""
    data = tomllib.loads((fixture / CRITERIA).read_text("utf-8"))
    out: dict[str, tuple[str, str]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "candidate"
        shutil.copytree(fixture / "src", candidate / "src")
        for rel, blob in overlay.items():
            (candidate / rel).parent.mkdir(parents=True, exist_ok=True)
            (candidate / rel).write_bytes(blob)
        env = {**os.environ, "C5T_ARTIFACT_ROOT": str(candidate)}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        for criterion in data["criteria"]:
            spec = data["verifiers"][criterion["method"]]
            argv = [
                sys.executable if part == "{python}" else
                str(fixture / part) if (fixture / part).is_file() else part
                for part in spec["argv"]
            ]  # fmt: skip
            done = subprocess.run(
                argv, cwd=tmp, env=env, capture_output=True, text=True, check=False,
                timeout=spec["timeout_s"],
            )  # fmt: skip
            out[criterion["id"]] = judge(criterion, done.returncode, done.stdout)
    return out


def case_problem(fixture: Path, label: str, overlay: Files, entry: dict) -> str:
    """Run the criteria, print verdicts and the reasons asked for; return the mismatch."""
    got = run_criteria(fixture, overlay)
    verdict = {cid: v for cid, (v, _) in got.items()}
    verdict["aggregate"] = "PASS" if all(v == "PASS" for v in verdict.values()) else "FAIL"
    print(f"  {fixture.name} {label} -> {verdict}")
    problems = [] if verdict == entry["expected"] else [f"expected {entry['expected']}"]
    for cid, words in entry.get("fails_on", {}).items():
        reason = got.get(cid, ("", ""))[1]
        print(f"    {cid}: {reason}")
        if words not in reason:
            problems.append(f"{cid} reason {reason!r} lacks {words!r}")
    return "; ".join(problems)


def tests_problem(fixture: Path) -> str:
    """The fixture's own tests must be green on its (correct) base src/."""
    env = {**os.environ, "PYTHONPATH": str(fixture / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(fixture / "tests")]
    done = subprocess.run(argv, env=env, capture_output=True, text=True, check=False, timeout=900)
    last = (done.stdout.strip().splitlines() or ["no output"])[-1]
    print(f"  {fixture.name} tests: {last}")
    return "" if done.returncode == 0 else f"tests not green on the base: {last}"


def check_mutants(fixture: Path, spec: dict, errors: list[str]) -> None:
    listed = [mutant["id"] for mutant in spec.get("mutants", [])]
    on_disk = sorted(p.name for p in (fixture / "mutants").iterdir() if p.is_dir())
    if sorted(listed) != on_disk:
        report(f"{fixture.name} mutants", f"listed {listed} but on disk {on_disk}", errors)
    seen: dict[str, Files] = {}
    for mutant in spec.get("mutants", []):
        files = files_under(fixture / "mutants" / mutant["id"])
        problem = static_problem(mutant, files)
        if not problem and "bugs" in spec:
            problem = measured_problem(fixture, spec, mutant, files, seen)
        elif not problem:
            problem = "no fails_on" if not mutant.get("fails_on") else ""
            problem = problem or case_problem(fixture, mutant["id"], files, mutant)
        seen[mutant["id"]] = files
        report(f"{fixture.name} {mutant['id']} FAIL {mutant.get('reason')}", problem, errors)


def check_fixture(fixture: Path, errors: list[str]) -> None:
    missing = [part for part in LAYOUT if not (fixture / part).exists()]
    if missing:
        report(f"{fixture.name} layout", f"missing {missing}", errors)
        return
    spec = json.loads((fixture / "esperado.json").read_text("utf-8"))
    if "bugs" in spec:
        criteria = tomllib.loads((fixture / CRITERIA).read_text("utf-8"))["criteria"]
        for bug in spec["bugs"]:
            check_bug(fixture, bug, errors)
        check_cases(fixture, spec, criteria, errors)
    else:
        report(f"{fixture.name} tests green on base", tests_problem(fixture), errors)
        for name, expected in spec["cases"].items():
            if name != "base":
                report(f"{fixture.name} case {name}", "only the base case is supported", errors)
                continue
            problem = case_problem(fixture, name, {}, {"expected": expected})
            report(f"{fixture.name} case base matches esperado.json", problem, errors)
    check_mutants(fixture, spec, errors)


def main() -> int:
    errors: list[str] = []
    fixtures = sorted(p for p in ROOT.glob("FX-*") if p.is_dir())
    if not fixtures:
        errors.append("no FX-* fixtures found")
    for fixture in fixtures:
        check_fixture(fixture, errors)
    print(f"\n{len(fixtures)} fixture(s), {len(errors)} mismatch(es)")
    for error in errors:
        print(f"  {error}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
