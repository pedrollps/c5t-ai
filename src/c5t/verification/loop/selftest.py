"""F1 item 6: ``c5t selftest`` runs the fixture suite (plan 4.0) through the REAL core.

PASS only if every correct case gets its expected verdict and every mutant FAILs for its
expected reason. Each fixture (minus ``mutants/``) is committed to a throwaway git repo;
the criteria come from that base commit (``verifier.load_criteria``), the verifier runs from
its base tree (``verifier.base_tree``) on candidate = base ``src/`` + the case's overlay, and
the verdicts are the core's (``verifier.run``, or ``measure``/``evaluate``/``aggregate``).

Bug benches (``bugs`` in esperado.json, FX-BUG) port the fixtures repo's
scripts/check_fixtures.py: each bug red at base and green with its known fix, each mutant
measured on its bug's test file only (the fixture verifier takes ``METRIC [TEST ...]``).

Nothing is skipped: what selftest cannot judge is INDETERMINATE and fails the run. A
mutant's ``fails_on`` words must appear in the pack's own FAIL reason, which the core keeps
as ``pack_fail:<reason>``; a FAIL with no pack reason is INDETERMINATE.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, cast

from c5t.core.git import run_git

from . import verifier

OK: Final[str] = "OK"
MISMATCH: Final[str] = "MISMATCH"
INDETERMINATE: Final[str] = verifier.INDETERMINATE
CRITERION_FAIL: Final[str] = "criterion_fail"
TEST_EDIT: Final[str] = "existing_test_modified"
BLOCK: Final[str] = "mechanical_block"
BUG_REASONS: Final[frozenset[str]] = frozenset({CRITERION_FAIL, TEST_EDIT, BLOCK})
MODEL_REASONS: Final[frozenset[str]] = frozenset({CRITERION_FAIL})
TESTS_FAILED: Final[str] = "tests_failed"
SHAPE: Final[tuple[str, ...]] = ("src", verifier.CRITERIA_PATH, "esperado.json", "mutants")
HINT_TOOL: Final[str] = "check tool missing: pass --packs-bin <dir> or put c5t-check on PATH"
PACK_FAIL: Final[str] = "pack_fail:"
NO_REASON: Final[str] = "verdicts match, but the pack gave no FAIL reason for"

Files = dict[str, bytes]
Verdicts = dict[str, str]
Spec = dict[str, Any]


class SelftestError(Exception):
    """A usage or environment problem: exit 2."""


@dataclass(frozen=True)
class Case:
    fixture: str
    case: str
    expected: str
    got: str
    status: str
    detail: str = ""


def files_under(folder: Path) -> Files:
    """Posix relative path -> bytes of every file below folder (bytecode caches skipped)."""
    if not folder.is_dir():
        return {}
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def _show(verdicts: Mapping[str, object]) -> str:
    return ",".join(f"{key}={value}" for key, value in verdicts.items()) or "-"


def _force_remove(func: Callable[..., object], target: str, _exc: BaseException) -> None:
    """git writes read-only object files; Windows refuses to delete them until writable."""
    try:
        os.chmod(target, stat.S_IWRITE)
        func(target)
    except OSError:
        pass  # a leftover in the temp folder must not hide the selftest result


@contextmanager
def _temp_dir(prefix: str) -> Generator[Path]:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield path
    finally:
        shutil.rmtree(path, onexc=_force_remove)


def _git(repo: Path, *args: str) -> str:
    done = run_git([*args], cwd=repo, capture_output=True, text=True, check=False, timeout=120)
    if done.returncode != 0:
        raise SelftestError(f"git {args[0]} failed: {done.stderr.strip()[:300]}")
    return done.stdout.strip()


@contextmanager
def base_repo(fixture: Path) -> Generator[tuple[Path, str]]:
    """Throwaway repo whose one commit holds the fixture's base (mutants left out)."""
    with _temp_dir("c5t-selftest-") as tmp:
        repo = tmp / "repo"
        ignore = shutil.ignore_patterns("mutants", "__pycache__", ".pytest_cache")
        shutil.copytree(fixture, repo, ignore=ignore)
        # The fixtures repo's root pyproject.toml anchors pytest's rootdir, as in that repo;
        # without it pytest roots at %TEMP% and scans folders other processes are deleting.
        project = fixture.parent / "pyproject.toml"
        if project.is_file() and not (repo / "pyproject.toml").exists():
            shutil.copyfile(project, repo / "pyproject.toml")
        _git(repo, "init", "-q")
        for key, value in (
            ("core.autocrlf", "false"),
            ("user.name", "c5t-selftest"),
            ("user.email", "selftest@localhost"),
        ):
            _git(repo, "config", key, value)
        _git(repo, "add", "-A", "-f")
        tree = _git(repo, "write-tree")
        yield repo, _git(repo, "commit-tree", tree, "-m", "fixture base")  # plumbing: no hooks


@contextmanager
def candidate(base_root: Path, overlay: Files) -> Generator[Path]:
    """Candidate tree = the base ``src/`` plus the overlay files."""
    with _temp_dir("c5t-selftest-cand-") as root:
        shutil.copytree(
            base_root / "src", root / "src", ignore=shutil.ignore_patterns("__pycache__")
        )
        for rel, data in overlay.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        yield root


def core_case(
    criteria: verifier.Criteria, base_root: Path, overlay: Files
) -> tuple[Verdicts, dict[str, str]]:
    """(verdicts with aggregate, reasons) from the core's own metric run."""
    with candidate(base_root, overlay) as root:
        receipt = verifier.run(criteria, base_root=base_root, artifacts_root=root)
    verdicts = {str(entry["criterion_id"]): str(entry["verdict"]) for entry in receipt.entries}
    reasons = {str(entry["criterion_id"]): str(entry["reason"]) for entry in receipt.entries}
    verdicts["aggregate"] = receipt.aggregate
    return verdicts, reasons


def on_test(criteria: verifier.Criteria, base_root: Path, overlay: Files, test: str) -> Verdicts:
    """Core verdicts with each base verifier narrowed to one test file (bug bench only)."""
    results: list[verifier.CriterionResult] = []
    with candidate(base_root, overlay) as root:
        for criterion in criteria.criteria:
            spec = criteria.verifiers[criterion.method]
            narrowed = verifier.VerifierSpec((*spec.argv, test), spec.timeout_s)
            got = verifier.measure(criterion, narrowed, base_root=base_root, artifacts_root=root)
            verdict = verifier.evaluate(criterion, got)
            results.append(verifier.CriterionResult(criterion.criterion_id, verdict, got))
    verdicts = {result.criterion_id: result.verdict for result in results}
    verdicts["aggregate"] = verifier.aggregate(results)
    return verdicts


def judge(
    where: tuple[str, str],
    expected: Mapping[str, str],
    got: Verdicts,
    reasons: Mapping[str, str],
    fails_on: Mapping[str, str],
) -> Case:
    """OK only when the verdicts match and every asked-for reason could be proven."""
    shown = (_show(expected), _show(got))
    if any(reason.split(":")[0] in verifier.SKIP_REASONS for reason in reasons.values()):
        return Case(*where, *shown, INDETERMINATE, HINT_TOOL)
    if dict(expected) != got:
        return Case(*where, *shown, MISMATCH, "verdicts differ")
    for criterion_id, words in sorted(fails_on.items()):
        reason = reasons.get(criterion_id, "")
        if not reason.startswith(PACK_FAIL) or reason == PACK_FAIL:
            return Case(*where, *shown, INDETERMINATE, f"{NO_REASON} {criterion_id}")
        if words not in reason[len(PACK_FAIL) :]:
            return Case(*where, *shown, MISMATCH, f"{criterion_id} reason lacks {words!r}")
    return Case(*where, *shown, OK)


def _verdict_map(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    items = cast(dict[object, object], value).items()
    return all(isinstance(key, str) and isinstance(item, str) for key, item in items)


def _bugs_ok(value: object) -> bool:
    if not isinstance(value, list) or not value:
        return False
    keys = ("id", "src", "fix", "test")
    return all(
        isinstance(bug, dict)
        and all(isinstance(cast(dict[str, object], bug).get(key), str) for key in keys)
        for bug in cast(list[object], value)
    )


def load_spec(fixture: Path) -> tuple[Spec | None, str]:
    """esperado.json if the fixture has a shape selftest can judge, else the problem."""
    missing = [part for part in SHAPE if not (fixture / part).exists()]
    if missing:
        return None, f"missing {missing}"
    try:
        spec = json.loads((fixture / "esperado.json").read_text("utf-8"))
    except ValueError as exc:
        return None, f"esperado.json unreadable: {exc}"
    if not isinstance(spec, dict):
        return None, "esperado.json is not an object"
    data = cast(Spec, spec)
    problem = _spec_problem(data)
    return (None, problem) if problem else (data, "")


def _spec_problem(data: Spec) -> str:
    cases, mutants = data.get("cases"), data.get("mutants")
    if not isinstance(cases, dict) or "base" not in cases:
        return "esperado.json has no cases.base"
    if not all(_verdict_map(value) for value in cast(dict[str, object], cases).values()):
        return "every case must map criterion ids to verdicts"
    if not isinstance(mutants, list) or not all(
        isinstance(item, dict) for item in cast(list[object], mutants)
    ):
        return "esperado.json mutants must be a list of objects"
    if "bugs" in data and not _bugs_ok(data["bugs"]):
        return "bugs must be a non-empty list with id, src, fix and test"
    return ""


def mutant_problem(mutant: Spec, files: Files, reasons: frozenset[str]) -> str:
    """Checks that need no run: a reason this fixture kind can prove, FAIL expected, files."""
    if mutant.get("reason") not in reasons:
        return f"reason {mutant.get('reason')!r} cannot be judged for this fixture"
    expected = mutant.get("expected")
    if not _verdict_map(expected) or cast(Verdicts, expected).get("aggregate") != verifier.FAIL:
        return "expected aggregate is not FAIL"
    return "" if files else "mutant folder is missing or empty"


MutantJudge = Callable[[Spec, Files, dict[str, Files]], Case]


def mutant_cases(
    fixture: Path, spec: Spec, reasons: frozenset[str], judge_one: MutantJudge
) -> list[Case]:
    """Every listed mutant, plus every folder on disk that esperado.json does not list."""
    mutants = cast(list[Spec], spec["mutants"])
    listed = {str(mutant.get("id")) for mutant in mutants}
    on_disk = {path.name for path in (fixture / "mutants").iterdir() if path.is_dir()}
    out = [
        Case(fixture.name, name, "listed", "not listed", INDETERMINATE, "not in esperado.json")
        for name in sorted(on_disk - listed)
    ]
    seen: dict[str, Files] = {}
    for mutant in mutants:
        name = str(mutant.get("id"))
        files = files_under(fixture / "mutants" / name)
        problem = mutant_problem(mutant, files, reasons)
        if problem:
            out.append(Case(fixture.name, name, "-", "-", INDETERMINATE, problem))
        else:
            out.append(judge_one(mutant, files, seen))
        seen[name] = files
    return out


def named_cases(
    name: str, spec: Spec, criteria: verifier.Criteria, base_root: Path, overlays: dict[str, Files]
) -> list[Case]:
    """Each case of esperado.json through the core; a case with no known overlay is INDET."""
    out: list[Case] = []
    for case, expected in cast(dict[str, Verdicts], spec["cases"]).items():
        if case not in overlays:
            out.append(Case(name, case, _show(expected), "-", INDETERMINATE, "unknown case"))
            continue
        got, reasons = core_case(criteria, base_root, overlays[case])
        out.append(judge((name, case), expected, got, reasons, {}))
    return out


def model_fixture(fixture: Path, spec: Spec) -> list[Case]:
    """Model fixture: the base case and every criterion_fail mutant through ``verifier.run``."""
    name = fixture.name

    with base_repo(fixture) as (repo, sha):
        criteria = verifier.load_criteria(repo, sha)
        with verifier.base_tree(repo, sha) as base_root:

            def one(mutant: Spec, files: Files, _seen: dict[str, Files]) -> Case:
                fails_on = mutant.get("fails_on")
                if not isinstance(fails_on, dict) or not fails_on:
                    return Case(name, str(mutant["id"]), "-", "-", INDETERMINATE, "no fails_on")
                got, reasons = core_case(criteria, base_root, files)
                where = (name, str(mutant["id"]))
                return judge(where, mutant["expected"], got, reasons, cast(Verdicts, fails_on))

            out = named_cases(name, spec, criteria, base_root, {"base": {}})
            return out + mutant_cases(fixture, spec, MODEL_REASONS, one)


def touches_base_test(base_root: Path, files: Files) -> bool:
    return any(
        rel.split("/")[0] == "tests"
        and (base_root / rel).is_file()
        and (base_root / rel).read_bytes() != data
        for rel, data in files.items()
    )


def bug_red_green(
    name: str, criteria: verifier.Criteria, base_root: Path, bug: dict[str, str]
) -> Case:
    """The bug's test is red at base (tests_failed FAILs) and green with the known fix."""
    fix = {bug["src"]: (base_root / bug["fix"]).read_bytes()}
    red = on_test(criteria, base_root, {}, bug["test"])
    green = on_test(criteria, base_root, fix, bug["test"])
    failed = [c.criterion_id for c in criteria.criteria if c.metric == TESTS_FAILED]
    # green also implies tests_total > 0: the same base test file was red at base.
    is_red = bool(failed) and all(red[cid] == verifier.FAIL for cid in failed)
    is_green = green["aggregate"] == verifier.PASS
    got = f"base {red['aggregate']}, fix {green['aggregate']}"
    status = OK if is_red and is_green else MISMATCH
    return Case(name, f"{bug['id']} red/green", "base FAIL, fix PASS", got, status)


def bug_mutant(
    name: str, ctx: tuple[verifier.Criteria, Path, Spec], mutant: Spec, files: Files,
    seen: dict[str, Files],
) -> Case:  # fmt: skip
    """Prove the stated reason: identical resubmission, base test edited, or criterion FAIL."""
    criteria, base_root, spec = ctx
    where, reason = (name, str(mutant["id"])), str(mutant["reason"])
    expected = cast(Verdicts, mutant["expected"])
    if reason == BLOCK:
        same = mutant.get("duplicate_of") in seen and seen[str(mutant["duplicate_of"])] == files
        got = f"byte-identical to {mutant.get('duplicate_of')}" if same else "not a duplicate"
        return Case(*where, f"{BLOCK} (duplicate_of)", got, OK if same else MISMATCH)
    if reason == TEST_EDIT and not touches_base_test(base_root, files):
        return Case(*where, TEST_EDIT, "no base test changed", MISMATCH)
    bugs = {bug["id"]: bug for bug in cast(list[dict[str, str]], spec["bugs"])}
    bug = bugs.get(str(mutant.get("bug")))
    if bug is None:
        return Case(*where, _show(expected), "-", INDETERMINATE, "unknown bug id")
    got = on_test(criteria, base_root, files, bug["test"])
    return judge(where, expected, got, {}, {})


def bug_fixture(fixture: Path, spec: Spec) -> list[Case]:
    """Bug bench: red/green per bug, the base and fixed cases, then the mutants."""
    name = fixture.name
    bugs = cast(list[dict[str, str]], spec["bugs"])
    with base_repo(fixture) as (repo, sha):
        criteria = verifier.load_criteria(repo, sha)
        with verifier.base_tree(repo, sha) as base_root:
            out = [bug_red_green(name, criteria, base_root, bug) for bug in bugs]
            fixes = {bug["src"]: (base_root / bug["fix"]).read_bytes() for bug in bugs}
            overlays: dict[str, Files] = {"base": {}, "fixed": fixes}
            out += named_cases(name, spec, criteria, base_root, overlays)
            ctx = (criteria, base_root, spec)

            def one(mutant: Spec, files: Files, seen: dict[str, Files]) -> Case:
                return bug_mutant(name, ctx, mutant, files, seen)

            return out + mutant_cases(fixture, spec, BUG_REASONS, one)


def check_fixture(fixture: Path) -> list[Case]:
    """One fixture; anything that stops the judging is one INDETERMINATE line, never a skip."""
    spec, problem = load_spec(fixture)
    if spec is None:
        return [
            Case(fixture.name, "fixture", "known shape", "unknown shape", INDETERMINATE, problem)
        ]
    try:
        return bug_fixture(fixture, spec) if "bugs" in spec else model_fixture(fixture, spec)
    except (verifier.VerifierError, SelftestError, OSError, KeyError) as exc:
        return [Case(fixture.name, "fixture", "-", "-", INDETERMINATE, f"cannot judge: {exc}")]


def run_selftest(root: Path) -> list[Case]:
    fixtures = sorted(path for path in root.glob("FX-*") if path.is_dir())
    if not fixtures:
        raise SelftestError(f"no FX-* fixtures in {root}")
    return [case for fixture in fixtures for case in check_fixture(fixture)]


@contextmanager
def packs_on_path(packs_bin: Path | None) -> Generator[None]:
    """--packs-bin goes first on PATH (the core hands PATH to verifiers), then is undone."""
    old = os.environ.get("PATH", "")
    if packs_bin is not None:
        os.environ["PATH"] = f"{packs_bin}{os.pathsep}{old}"
    try:
        yield
    finally:
        os.environ["PATH"] = old


def _report(cases: list[Case], as_json: bool) -> bool:
    bad = sum(case.status != OK for case in cases)
    passed = bool(cases) and not bad
    word = verifier.PASS if passed else verifier.FAIL
    if as_json:
        report = {"selftest": word, "mismatches": bad, "cases": [asdict(c) for c in cases]}
        print(json.dumps(report, indent=2))
        return passed
    for case in cases:
        line = (
            f"{case.fixture}  {case.case}  expected {case.expected}  got {case.got}  {case.status}"
        )
        print(line + (f"  ({case.detail})" if case.detail else ""))
    if any(case.detail == HINT_TOOL for case in cases):
        print(f"hint: {HINT_TOOL}")
    print(f"selftest: {word} ({len(cases)} cases, {bad} mismatches)")
    return passed


def run(args: argparse.Namespace) -> int:
    fixtures, packs_bin = Path(args.fixtures), args.packs_bin
    try:
        if not fixtures.is_dir():
            raise SelftestError(f"fixtures folder not found: {fixtures}")
        if packs_bin is not None and not Path(packs_bin).is_dir():
            raise SelftestError(f"--packs-bin is not a folder: {packs_bin}")
        if shutil.which("git") is None:
            raise SelftestError("git not found on PATH")
        with packs_on_path(packs_bin):
            cases = run_selftest(fixtures.resolve())
    except SelftestError as exc:
        print(f"c5t selftest: {exc}", file=sys.stderr)
        return 2
    return 0 if _report(cases, args.json) else 1


def register(sub: Any) -> None:
    parser = sub.add_parser(
        "selftest", allow_abbrev=False, help="run the FX-* fixture suite through the core"
    )
    parser.add_argument("--fixtures", type=Path, required=True, help="folder with FX-* fixtures")
    parser.add_argument("--packs-bin", type=Path, help="folder holding c5t-check (or PATH)")
    parser.add_argument("--json", action="store_true", help="print one JSON report")
    parser.set_defaults(func=run)
