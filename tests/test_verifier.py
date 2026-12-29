"""Acceptance tests for the minimal Verifier: it measures, the core decides.

Everything runs the fake verifier through a real `subprocess` (argv/env only, no
monkeypatch): the point of the module is the boundary, so the tests cross it.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, verifier
from c5t.verification.loop.verifiers import dummy

CRITERIA = ".c5t/criteria.toml"
# The verifier script is committed to the base, next to the criteria: the branch never
# supplies it. `c5t/verifiers/dummy.py` is copied there byte for byte.
DUMMY = ["{python}", "tools/dummy.py"]
PACKAGES = '[tool.c5t]\npackages = ["c5t"]\n'
_DUMMY_SOURCE = (
    Path(__file__).resolve().parent.parent / "src/c5t/verification/loop" / "verifiers" / "dummy.py"
)


def _ship_dummy(repo: Path) -> None:
    """Put the fake verifier in the base tree, exactly as a real repo would."""
    target = repo / "tools" / "dummy.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_DUMMY_SOURCE.read_bytes())


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run_tool(["git", *args], cwd=repo, check=check, capture_output=True, text=True)


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _criteria(entries: str, argv: list[str] | None = None, timeout: float = 60) -> str:
    """One [verifiers.dummy] table plus the given [[criteria]] entries."""
    argv_json = json.dumps(DUMMY if argv is None else argv)
    return f"[verifiers.dummy]\nargv = {argv_json}\ntimeout_s = {timeout}\n\n{entries}"


def _criterion(
    cid: str = "dummy.value",
    *,
    comparator: str = "<=",
    target: str = "10.0",
    tolerance: str | None = "0.0",
    unit: str = "1",
    method: str = "dummy",
    metric: str = "value",
) -> str:
    body = (
        f'[[criteria]]\nid = "{cid}"\nmetric = "{metric}"\nunit = "{unit}"\n'
        f'comparator = "{comparator}"\ntarget = {target}\nmethod = "{method}"\n'
    )
    if tolerance is not None:
        body += f"tolerance = {tolerance}\n"
    return body + "\n"


@copy_cached
def _empty_repo(repo: Path) -> None:
    """An initialised repo with the test identity and no commits (same for every variant)."""
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "core.autocrlf", "false")


@copy_cached
def _repo(root: Path, criteria: str | None = None) -> Path:
    """A repo whose base commit carries the criteria and the base verifier script."""
    repo = root / "repo"
    _empty_repo(repo)
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(PACKAGES, encoding="utf-8")
    metric = repo / "metric.json"
    metric.write_text('{"value": 1.0, "unit": "1"}\n', encoding="utf-8")
    _ship_dummy(repo)
    if criteria is not None:
        (repo / ".c5t").mkdir()
        (repo / CRITERIA).write_text(criteria, encoding="utf-8", newline="\n")
    _commit(repo, "base")
    _git(repo, "branch", "-m", "main")
    return repo


def _base(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _spec(argv: list[str] | None = None, timeout: float = 60) -> verifier.VerifierSpec:
    return verifier.VerifierSpec(tuple(DUMMY if argv is None else argv), timeout)


def _measure(
    criterion: verifier.Criterion,
    repo: Path,
    *args: str,
    spec: verifier.VerifierSpec | None = None,
    artifacts: Path | None = None,
) -> verifier.Measurement:
    return verifier.measure(
        criterion,
        spec or _spec([*DUMMY, *args], timeout=15),
        base_root=repo,
        artifacts_root=artifacts or repo,
    )


def _one(comparator: str = "<=", target: str = "10.0", tolerance: str | None = "0.0"):
    return verifier.Criterion("dummy.value", "value", "1", comparator, float(target), 0.0, "dummy")


# --- 1, 2, 14, 15: verdicts and counter comparisons -------------------------


def test_value_inside_target_passes_with_value_and_unit(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    criterion = _one()
    measurement = _measure(criterion, repo, "--value", "9.5", "--unit", "1")
    assert verifier.evaluate(criterion, measurement) == verifier.PASS
    receipt = verifier.run(
        verifier.load_criteria(repo, _base(repo)),
        base_root=repo,
        artifacts_root=repo,
    )
    # the criteria file drives the same dummy verifier, whose artifact says 1.0
    entry = receipt.entries[0]
    assert entry["value"] == 1.0
    assert entry["unit"] == "1"
    assert entry["verdict"] == verifier.PASS
    assert receipt.aggregate == verifier.PASS
    assert measurement.value == 9.5 and measurement.unit == "1"


def test_value_outside_target_fails(tmp_path: Path) -> None:
    criterion = _one()
    measurement = _measure(criterion, _repo(tmp_path, _criteria(_criterion())), "--value", "10.5")
    assert verifier.evaluate(criterion, measurement) == verifier.FAIL


@pytest.mark.parametrize(
    "comparator,target,value,expected",
    [
        ("<=", "10", "10", verifier.PASS),
        (">=", "10", "10", verifier.PASS),
        ("==", "10", "10", verifier.PASS),
        ("<=", "10", "10.0001", verifier.FAIL),
        (">=", "10", "9.9999", verifier.FAIL),
        ("==", "10", "10.0001", verifier.FAIL),
    ],
)
def test_comparators_are_inclusive(
    tmp_path: Path, comparator: str, target: str, value: str, expected: str
) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    criterion = verifier.Criterion("c", "value", "1", comparator, float(target), 0.0, "dummy")
    assert verifier.evaluate(criterion, _measure(criterion, repo, "--value", value)) == expected


def test_within_is_inclusive_on_both_edges(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    criterion = verifier.Criterion("c", "value", "1", "within", 10.0, 0.5, "dummy")
    assert (
        verifier.evaluate(criterion, _measure(criterion, repo, "--value", "10.5")) == verifier.PASS
    )
    assert (
        verifier.evaluate(criterion, _measure(criterion, repo, "--value", "9.5")) == verifier.PASS
    )
    assert (
        verifier.evaluate(criterion, _measure(criterion, repo, "--value", "10.5001"))
        == verifier.FAIL
    )


# --- 3: timeout and no orphan process ---------------------------------------


def test_hang_is_indeterminate_and_kills_the_whole_tree(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    marker = tmp_path / "orphan.txt"
    criterion = _one()
    started = time.monotonic()
    measurement = _measure(
        criterion,
        repo,
        "--sleep",
        "60",
        "--child-marker",
        str(marker),
        spec=_spec([*DUMMY, "--sleep", "60", "--child-marker", str(marker)], timeout=2),
    )
    elapsed = time.monotonic() - started
    assert measurement.reason == "timeout"
    assert verifier.evaluate(criterion, measurement) == verifier.INDETERMINATE
    assert verifier.aggregate(
        [verifier.CriterionResult("c", verifier.INDETERMINATE, measurement)]
    ) == (verifier.FAIL)
    assert elapsed < 30
    time.sleep(4)  # the grandchild would have written after 2s; the job object kills it
    assert not marker.exists()


# --- 4, 5, 6, 7: indeterminate reasons --------------------------------------


def test_nonzero_rc_is_indeterminate(tmp_path: Path) -> None:
    criterion = _one()
    measurement = _measure(criterion, _repo(tmp_path, _criteria(_criterion())), "--rc", "3")
    assert measurement.rc == 3
    assert measurement.reason == "rc_nonzero"
    assert verifier.evaluate(criterion, measurement) == verifier.INDETERMINATE


@pytest.mark.parametrize(
    "payload",
    [
        "not json at all",
        '{"unit": "1"}',
        '{"value": NaN, "unit": "1"}',
        '{"value": Infinity, "unit": "1"}',
        '{"value": -Infinity, "unit": "1"}',
        '{"value": true, "unit": "1"}',
        '["value", 1.0]',
    ],
)
def test_bad_payload_is_indeterminate(tmp_path: Path, payload: str) -> None:
    criterion = _one()
    measurement = _measure(criterion, _repo(tmp_path, _criteria(_criterion())), "--json", payload)
    assert measurement.reason
    assert measurement.value is None
    assert verifier.evaluate(criterion, measurement) == verifier.INDETERMINATE


def test_true_never_becomes_one(tmp_path: Path) -> None:
    criterion = _one()
    measurement = _measure(
        criterion,
        _repo(tmp_path, _criteria(_criterion())),
        "--json",
        '{"value": true, "unit": "1"}',
    )
    assert measurement.value is None
    assert measurement.reason == "value_invalid"


def test_wrong_unit_is_indeterminate(tmp_path: Path) -> None:
    criterion = _one()
    measurement = _measure(
        criterion, _repo(tmp_path, _criteria(_criterion())), "--value", "1", "--unit", "A"
    )
    assert measurement.reason == "unit_mismatch"
    assert verifier.evaluate(criterion, measurement) == verifier.INDETERMINATE


def test_missing_executable_is_indeterminate_missing_tool(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    criterion = _one()
    measurement = _measure(
        criterion, repo, spec=verifier.VerifierSpec(("definitely-not-a-tool-xyz",), 5)
    )
    assert measurement.reason == "missing_tool"
    assert verifier.evaluate(criterion, measurement) == verifier.INDETERMINATE


def test_missing_interpreted_module_is_indeterminate(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    measurement = _measure(_one(), repo, spec=_spec(["{python}", "tools/nope.py"]))
    assert measurement.rc != 0
    assert verifier.evaluate(_one(), measurement) == verifier.INDETERMINATE


# --- 8, 12: aggregation -----------------------------------------------------


def test_zero_criteria_fails_vacuously(tmp_path: Path) -> None:
    repo = _repo(tmp_path)  # no .c5t/criteria.toml on the base at all
    criteria = verifier.load_criteria(repo, _base(repo))
    assert criteria.criteria == () and criteria.sha256 == ""
    receipt = verifier.run(criteria, base_root=repo, artifacts_root=repo)
    assert receipt.aggregate == verifier.FAIL
    assert receipt.entries == ()


def test_pass_plus_indeterminate_fails(tmp_path: Path) -> None:
    passed = verifier.Measurement("a", 1.0, "1", 0, 0.1)
    unknown = verifier.Measurement("b", None, None, None, 0.1, "timeout")
    results = [
        verifier.CriterionResult("a", verifier.PASS, passed),
        verifier.CriterionResult("b", verifier.INDETERMINATE, unknown),
    ]
    assert verifier.aggregate(results) == verifier.FAIL


def test_one_fail_dominates_pass(tmp_path: Path) -> None:
    ok = verifier.Measurement("a", 1.0, "1", 0, 0.1)
    bad = verifier.Measurement("b", 99.0, "1", 0, 0.1)
    results = [
        verifier.CriterionResult("a", verifier.PASS, ok),
        verifier.CriterionResult("b", verifier.FAIL, bad),
    ]
    assert verifier.aggregate(results) == verifier.FAIL


# --- 9, 10: base is authoritative -------------------------------------------


def test_branch_criteria_change_does_not_change_the_base_receipt(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion(target="10.0")))
    base = _base(repo)
    base_sha = verifier.load_criteria(repo, base).sha256
    # the branch rewrites the criteria to accept anything
    (repo / CRITERIA).write_text(
        _criteria(_criterion(target="1e9")), encoding="utf-8", newline="\n"
    )
    _commit(repo, "loosen the criteria on the branch")
    assert verifier.load_criteria(repo, base).sha256 == base_sha
    assert verifier.load_criteria(repo, "HEAD").sha256 != base_sha
    assert verifier.load_criteria(repo, base).criteria[0].target == 10.0


def test_criteria_sha_is_over_raw_bytes(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    text = _criteria(_criterion())
    (repo / ".c5t").mkdir()
    (repo / CRITERIA).write_bytes(b"\r\n" + text.replace("\n", "\r\n").encode("utf-8"))
    base = _commit(repo, "crlf criteria")
    raw = run_tool(
        ["git", "cat-file", "blob", f"{base}:{CRITERIA}"],
        cwd=repo,
        check=True,
        capture_output=True,
    ).stdout
    assert b"\r\n" in raw  # core.autocrlf=false: the blob keeps CRLF
    assert verifier.load_criteria(repo, base).sha256 == hashlib.sha256(raw).hexdigest()


def test_branch_always_pass_script_is_ignored_in_favour_of_the_base(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion(target="5.0")))
    base = _base(repo)
    (repo / "verifier.py").write_text(
        'import json\nprint(json.dumps({"value": 0.0, "unit": "1"}))\n', encoding="utf-8"
    )
    _commit(repo, "branch script that always passes")
    criteria = verifier.load_criteria(repo, base)
    spec = verifier.VerifierSpec(("{python}", "verifier.py"), 5.0)
    with verifier.base_tree(repo, base) as tree:
        measurement = verifier.measure(
            criteria.criteria[0], spec, base_root=tree, artifacts_root=repo
        )
    # the base tree has no verifier.py, so the branch's always-pass script is never used
    assert measurement.reason == "missing_tool" or measurement.rc != 0
    assert verifier.evaluate(criteria.criteria[0], measurement) == verifier.INDETERMINATE


def test_base_tree_materializes_the_base_not_the_worktree(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    base = _base(repo)
    (repo / "marker.txt").write_text("branch\n", encoding="utf-8")
    with verifier.base_tree(repo, base) as tree:
        assert (tree / CRITERIA).is_file()
        assert not (tree / "marker.txt").exists()
        assert (tree / "metric.json").read_text(encoding="utf-8").startswith('{"value": 1.0')


def test_stdout_over_one_mib_is_refused_not_buffered(tmp_path: Path) -> None:
    """The cap is read at 1 MiB + 1: a runaway verifier is INDETERMINATE, never parsed."""
    repo = _repo(tmp_path / "repo", _criteria(_criterion()))
    flood = 'import sys; sys.stdout.write(\'{"value": 1.0, "unit": "1"}\' + \' \' * (2 << 20))'
    measurement = _measure(_one(), repo, spec=_spec(["{python}", "-c", flood]))
    assert measurement.reason == "stdout_too_large"
    assert measurement.value is None
    assert verifier.evaluate(_one(), measurement) == verifier.INDETERMINATE


# --- 11: environment allowlist ------------------------------------------------


def test_secret_and_unlisted_env_do_not_reach_the_verifier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("C5T_TEST_SECRET", "do-not-leak")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-do-not-leak")
    repo = _repo(tmp_path, _criteria(_criterion()))
    dump = tmp_path / "env.json"
    _measure(
        _one(),
        repo,
        "--dump-env",
        str(dump),
        artifacts=tmp_path,
    )
    seen = json.loads(dump.read_text(encoding="utf-8"))
    assert "C5T_TEST_SECRET" not in seen
    assert "OPENAI_API_KEY" not in seen
    assert "do-not-leak" not in json.dumps(seen)
    assert seen["C5T_ARTIFACT_ROOT"] == str(tmp_path)
    assert seen["PYTHONSAFEPATH"] == "1"
    assert seen["PYTHONNOUSERSITE"] == "1"
    assert seen["PYTHONPATH"] == str(repo)


def test_json_py_in_the_artifact_root_is_never_imported(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo", _criteria(_criterion()))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "json.py").write_text(
        'raise SystemExit("malicious json.py was imported")\n', encoding="utf-8"
    )
    (artifacts / "metric.json").write_text('{"value": 7.0, "unit": "1"}\n', encoding="utf-8")
    measurement = _measure(_one(), repo, "--artifact", "metric.json", artifacts=artifacts)
    assert measurement.value == 7.0
    assert measurement.reason == ""


def test_verifier_cwd_is_not_the_artifact_root(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo", _criteria(_criterion()))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    probe = "pathlib.Path('cwd.txt').write_text(str(pathlib.Path.cwd()))"
    argv = ["{python}", "-c", f"import pathlib; {probe}"]
    _measure(_one(), repo, spec=_spec(argv), artifacts=artifacts)
    assert not (artifacts / "cwd.txt").exists()
    assert not (repo / "cwd.txt").exists()


# --- 14: parse errors -------------------------------------------------------


@pytest.mark.parametrize(
    "entries",
    [
        _criterion(comparator="within", tolerance=None),
        _criterion(comparator="within", tolerance="-0.1"),
        _criterion(target="nan"),
        _criterion(target="inf"),
        _criterion(target="-inf"),
        _criterion(tolerance="nan"),
        _criterion(tolerance="inf"),
        _criterion(comparator="!="),
        _criterion(method="ghost"),
        _criterion(metric=""),
        _criterion(cid=""),
    ],
)
def test_invalid_criteria_raise_a_parse_error(tmp_path: Path, entries: str) -> None:
    repo = _repo(tmp_path, _criteria(entries))
    with pytest.raises(verifier.VerifierError) as excinfo:
        verifier.load_criteria(repo, _base(repo))
    assert excinfo.value.reason == "criteria_invalid"


def test_verifier_without_timeout_is_rejected(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        '[verifiers.dummy]\nargv = ["{python}", "-m", "c5t.verification.loop.verifiers.dummy"]\n',
    )
    with pytest.raises(verifier.VerifierError, match="timeout_s"):
        verifier.load_criteria(repo, _base(repo))


def test_duplicate_criterion_ids_are_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion() + _criterion()))
    with pytest.raises(verifier.VerifierError, match="duplicate"):
        verifier.load_criteria(repo, _base(repo))


def test_within_without_tolerance_never_reaches_the_worktree(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion(comparator="within", tolerance=None)))
    with pytest.raises(verifier.VerifierError, match="tolerance"):
        verifier.load_criteria(repo, _base(repo))


# --- 13: a forged receipt cannot pass the merge check ------------------------


def _metric_spec(**overrides: object) -> intent.IntentSpec:
    fields: dict[str, object] = {
        "kind": "perf",
        "title": "measure dummy",
        "scope": ("calc.py",),
        "hypothesis": "the metric is declared",
        "evidence": "calc.py:1",
        "metric_name": "value",
        "metric_unit": "1",
        "baseline": "10",
        "target": "10",
        "comparator": "<=",
        "method": "dummy",
    }
    fields.update(overrides)
    kind = str(fields.pop("kind"))
    return intent.IntentSpec(kind=kind, **fields)  # type: ignore[arg-type]


@copy_cached
def _measured_repo(root: Path, *, value: float, scope: tuple[str, ...] = ("calc.py",)) -> Path:
    """A repo whose base carries `.c5t/criteria.toml`, dummy and the artifact."""
    repo = root / "repo"
    _empty_repo(repo)
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(PACKAGES, encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "metric.json").write_text(json.dumps({"value": value, "unit": "1"}), encoding="utf-8")
    (repo / "c5t").mkdir()
    (repo / "c5t" / "__init__.py").write_text("", encoding="utf-8")
    _ship_dummy(repo)
    (repo / ".c5t").mkdir()
    (repo / CRITERIA).write_text(
        _criteria(_criterion(target="10.0"), argv=[*DUMMY, "--artifact", "metric.json"]),
        encoding="utf-8",
        newline="\n",
    )
    _commit(repo, "base")
    _git(repo, "branch", "-m", "main")
    return repo


def _conn(tmp_path: Path) -> sqlite3.Connection:
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection)
    return connection


def test_metric_verification_measures_the_staged_tree(tmp_path: Path) -> None:
    repo = _measured_repo(tmp_path, value=4.0)
    base = _base(repo)
    conn = _conn(tmp_path)
    try:
        created = intent.new_intent(conn, _metric_spec(), repo=repo)
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
        detail = json.loads(
            conn.execute(
                "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?",
                (created.intent_id, "verified"),
            ).fetchone()[0]
        )
    finally:
        conn.close()
    assert result.status == "verified"
    assert detail["verifier_protocol"] == 1
    assert detail["aggregate"] == verifier.PASS
    assert detail["criteria_sha"] == verifier.load_criteria(repo, base).sha256
    assert detail["results"][0]["value"] == 4.0
    assert detail["results"][0]["unit"] == "1"
    assert detail["results"][0]["verdict"] == verifier.PASS


def test_metric_verification_fails_when_the_artifact_is_out_of_target(tmp_path: Path) -> None:
    repo = _measured_repo(tmp_path, value=99.0)
    base = _base(repo)
    conn = _conn(tmp_path)
    try:
        created = intent.new_intent(conn, _metric_spec(), repo=repo)
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
        detail = json.loads(
            conn.execute(
                "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?",
                (created.intent_id, "failed"),
            ).fetchone()[0]
        )
    finally:
        conn.close()
    assert result.status == "failed"
    assert detail["aggregate"] == verifier.FAIL
    assert detail["results"][0]["verdict"] == verifier.FAIL


def test_metric_verification_without_criteria_on_base_fails(tmp_path: Path) -> None:
    repo = _measured_repo(tmp_path, value=1.0)
    conn = _conn(tmp_path)
    try:
        created = intent.new_intent(conn, _metric_spec(), repo=repo)
        _git(repo, "rm", "-q", CRITERIA)  # criteria exist only before this commit
        _git(repo, "commit", "-q", "-m", "drop the criteria")
        empty_base = _base(repo)
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=empty_base)
    finally:
        conn.close()
    assert result.status == "failed"


def test_merge_check_refuses_a_forged_receipt_with_a_failing_measurement(
    tmp_path: Path,
) -> None:
    """13: a receipt that says "verified" cannot survive a failing re-measurement."""
    repo = _measured_repo(tmp_path, value=99.0)  # the artifact is out of target
    base = _base(repo)
    _git(repo, "checkout", "-q", "-b", "feat/forged")
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    intent_id = "CI-forged000001"
    _git(repo, "add", "calc.py", "metric.json")
    _git(repo, "commit", "-q", "-m", f"in scope\n\nIntent: {intent_id}")
    commit = _git(repo, "rev-parse", "HEAD").stdout.strip()
    tree = _git(repo, "rev-parse", f"{commit}^{{tree}}").stdout.strip()
    judge_hash = _git(repo, "rev-parse", f"{base}:c5t").stdout.strip()
    scope = ["calc.py"]
    forged_event = json.dumps(
        {
            "judge_source": "base",
            "judge_hash": judge_hash,
            "staged_tree_sha": tree,
            "verifier_protocol": 1,
            "criteria_sha": verifier.load_criteria(repo, base).sha256,
            "aggregate": verifier.PASS,
            "results": [],
        },
        sort_keys=True,
    )
    conn = _conn(tmp_path)
    try:
        now = db.utc_now()
        with db.transaction(conn):
            conn.execute(
                "INSERT INTO change_intents (intent_id, created_at, kind, title, hypothesis,"
                " evidence, metric_name, metric_unit, baseline, target, comparator, method,"
                " scope_json, tests_json, risk, branch, status, detail, base_sha, scope_sha)"
                " VALUES (?, ?, 'perf', 'forged', 'h', 'calc.py:1', 'value', '1', '10', '10',"
                " '<=', 'dummy', ?, '[]', 'low', 'feat/forged', 'verified', 'forged', ?, ?)",
                (
                    intent_id,
                    now,
                    json.dumps(scope),
                    base,
                    intent.scope_sha(repo, scope, source=f"commit:{commit}"),
                ),
            )
            conn.execute(
                "INSERT INTO change_intent_events(intent_id,"
                " ts, action, detail) VALUES (?, ?, ?, ?)",
                (intent_id, now, "verified", forged_event),
            )
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "main judge re-execution failed" in " ".join(result.violations)


def test_merge_check_rejudges_physics_with_the_same_dispatch(tmp_path: Path) -> None:
    """The receipt covers the index, the commit carries that index: the re-judgment runs."""
    repo = _measured_repo(tmp_path, value=4.0, scope=("calc.py", "metric.json"))
    base = _base(repo)
    _git(repo, "checkout", "-q", "-b", "feat/physics")
    conn = _conn(tmp_path)
    try:
        created = intent.new_intent(
            conn, _metric_spec(kind="physics", scope=("calc.py", "metric.json")), repo=repo
        )
        (repo / "calc.py").write_text("VALUE = 3\n", encoding="utf-8")
        _git(repo, "add", "calc.py")
        assert (
            intent.verify_intent(conn, created.intent_id, repo=repo, base=base).status == "verified"
        )
        _git(repo, "commit", "-q", "-m", f"in scope\n\nIntent: {created.intent_id}")
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is True


def test_merge_check_refuses_physics_when_the_metric_reproves(tmp_path: Path) -> None:
    """A physics receipt saying "verified" dies at the re-measurement, not at the receipt."""
    repo = _measured_repo(tmp_path, value=99.0)  # out of target
    base = _base(repo)
    _git(repo, "checkout", "-q", "-b", "feat/physics-bad")
    intent_id = "CI-forgedphys01"
    (repo / "calc.py").write_text("VALUE = 3\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "metric.json")
    _git(repo, "commit", "-q", "-m", f"in scope\n\nIntent: {intent_id}")
    commit = _git(repo, "rev-parse", "HEAD").stdout.strip()
    tree = _git(repo, "rev-parse", f"{commit}^{{tree}}").stdout.strip()
    scope = ["calc.py", "metric.json"]
    forged_event = json.dumps(
        {
            "judge_source": "base",
            "judge_hash": _git(repo, "rev-parse", f"{base}:c5t").stdout.strip(),
            "staged_tree_sha": tree,
            "verifier_protocol": 1,
            "criteria_sha": verifier.load_criteria(repo, base).sha256,
            "aggregate": verifier.PASS,
            "results": [],
        },
        sort_keys=True,
    )
    conn = _conn(tmp_path)
    try:
        now = db.utc_now()
        with db.transaction(conn):
            conn.execute(
                "INSERT INTO change_intents (intent_id, created_at, kind, title, hypothesis,"
                " evidence, metric_name, metric_unit, baseline, target, comparator, method,"
                " scope_json, tests_json, risk, branch, status, detail, base_sha, scope_sha)"
                " VALUES (?, ?, 'physics', 'forged', 'h', 'calc.py:1', 'value', '1', '10', '10',"
                " '<=', 'dummy', ?, '[]', 'low', 'feat/physics-bad', 'verified', 'forged', ?, ?)",
                (
                    intent_id,
                    now,
                    json.dumps(scope),
                    base,
                    intent.scope_sha(repo, scope, source=f"commit:{commit}"),
                ),
            )
            conn.execute(
                "INSERT INTO change_intent_events(intent_id,"
                " ts, action, detail) VALUES (?, ?, ?, ?)",
                (intent_id, now, "verified", forged_event),
            )
        result = intent.merge_check(conn, repo=repo, base="main")
    finally:
        conn.close()
    assert result.allowed is False
    assert "main judge re-execution failed" in " ".join(result.violations)


# --- dispatch: fix keeps working, kinds are explicit ------------------------


def test_judge_execute_rejects_kinds_without_a_metric(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _criteria(_criterion()))
    conn = _conn(tmp_path)
    try:
        created = intent.new_intent(
            conn, intent.IntentSpec("feature", "feature", ("calc.py",), tests=("true",)), repo=repo
        )
    finally:
        conn.close()
    with pytest.raises(intent.IntentVerificationError, match="physics or perf"):
        intent._judge_execute(repo, created.intent_id, _base(repo), tmp_path / "c5t.db")


def test_fix_path_still_expects_red_then_green(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "pyproject.toml").write_text('[tool.c5t]\npackages = ["calc"]\n', encoding="utf-8")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n", encoding="utf-8"
    )
    _commit(repo, "add calc and a red test")
    base = _base(repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    conn = _conn(tmp_path)
    try:
        created = intent.new_intent(
            conn,
            intent.IntentSpec(
                "fix",
                "make it green",
                ("calc.py",),
                hypothesis="calc starts at 0",
                evidence="calc.py:1",
                tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
            ),
            repo=repo,
        )
        result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base)
    finally:
        conn.close()
    assert result.status == "verified"
    assert "red->green proven" in result.detail


def test_dummy_main_in_process_covers_cli_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert dummy.main(["--value", "1", "--unit", "u"]) == 0
    assert json.loads(capsys.readouterr().out) == {"value": 1.0, "unit": "u"}

    assert dummy.main(["--json", '{"value": 2.0, "unit": "u"}', "--rc", "3"]) == 3
    assert capsys.readouterr().out.strip() == '{"value": 2.0, "unit": "u"}'

    env_path = tmp_path / "env.json"
    assert dummy.main(["--dump-env", str(env_path), "--sleep", "0"]) == 0
    assert isinstance(json.loads(env_path.read_text(encoding="utf-8")), dict)


def test_kill_tree_posix_falls_back_to_process_kill() -> None:
    if os.name != "nt":
        pytest.skip("Windows fallback; POSIX uses killpg")

    class FakeProcess:
        pid = 1
        killed = False

        def kill(self) -> None:
            self.killed = True

    process = FakeProcess()
    verifier._kill_tree_posix(process)  # type: ignore[arg-type]
    assert process.killed


def _criterion_obj(*, optional: bool = False) -> verifier.Criterion:
    return verifier.Criterion("c1", "value", "1", "<=", 10.0, 0.0, "dummy", optional)


def _missing(reason: str) -> verifier.Measurement:
    return verifier.Measurement("c1", None, None, None, 0.0, reason)


@pytest.mark.parametrize("reason", ["tool_missing", "license_missing"])
def test_optional_missing_tool_is_skipped(reason: str) -> None:
    assert verifier.evaluate(_criterion_obj(optional=True), _missing(reason)) == verifier.SKIPPED


def test_non_optional_missing_tool_is_indeterminate() -> None:
    assert verifier.evaluate(_criterion_obj(), _missing("tool_missing")) == verifier.INDETERMINATE


def test_all_skipped_is_fail_and_skipped_plus_pass_is_pass() -> None:
    skipped = verifier.CriterionResult("c1", verifier.SKIPPED, _missing("tool_missing"))
    passed = verifier.CriterionResult(
        "c2", verifier.PASS, verifier.Measurement("c2", 1.0, "1", 0, 0.1)
    )
    assert verifier.aggregate([skipped]) == verifier.FAIL
    assert verifier.aggregate([skipped, passed]) == verifier.PASS
