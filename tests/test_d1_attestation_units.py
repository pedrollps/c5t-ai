"""Unit coverage for the D1 attestation and waiver rules (attest.py and the intent.py checks)."""

from __future__ import annotations

import hashlib
import inspect
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import attest, intent, merge

BASE = "abcdef0123456789"


@pytest.fixture
def key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> bytes:
    path = tmp_path / "attest.key"
    path.write_bytes(b"k" * 32)
    monkeypatch.setenv(attest.ATTESTATION_KEY_ENV, str(path))
    return path.read_bytes()


def _intent(kind: str = "fix") -> intent.Intent:
    return intent.Intent(
        "CI-unit",
        "",
        kind,
        "t",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        ("a.py",),
        (),
        "low",
        "open",
        None,
        "",
        branch="wip/unit",
    )


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_tool(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.py").write_text("A = 1\n", encoding="utf-8")
    run_tool(["git", "add", "a.py"], cwd=repo, check=True)
    _commit(repo)
    return repo


def _commit(repo: Path, *args: str) -> None:
    run_tool(
        ["git", "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-qm", "c", *args],
        cwd=repo,
        check=True,
    )


def _head(repo: Path) -> str:
    return run_tool(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _tree(repo: Path) -> str:
    return run_tool(
        ["git", "write-tree"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _write_attestation(repo: Path, key: bytes, **overrides: object) -> None:
    record: dict[str, object] = {
        "intent_id": "CI-unit",
        "tree_sha": _tree(repo),
        "base_commit": _head(repo)[:7],
        "exit_code": 0,
        "approved_by": "Owner",
        "allowed_paths": ["docs/a.md"],
    }
    record.update(overrides)
    record["mac"] = attest._sign(record, key)  # pyright: ignore[reportPrivateUsage]
    path = attest.attestation_path(repo, "CI-unit")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")


# --- attest.py ---------------------------------------------------------------


def test_key_path_defaults_to_private_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(attest.ATTESTATION_KEY_ENV, raising=False)
    monkeypatch.setenv("C5T_DATA_DIR", str(tmp_path))
    assert attest.key_path() == (tmp_path / "private" / "attest.key").resolve()


def test_load_key_missing_without_create(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(attest.ATTESTATION_KEY_ENV, str(tmp_path / "none.key"))
    with pytest.raises(attest.AttestError, match="missing"):
        attest.load_key()


def test_load_key_creates_then_rejects_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "new.key"
    monkeypatch.setenv(attest.ATTESTATION_KEY_ENV, str(path))
    assert len(attest.load_key(create=True)) == 32
    path.write_bytes(b"short")
    with pytest.raises(attest.AttestError, match="too short"):
        attest.load_key()


def test_verify_record_rejects_bad_shapes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert attest.verify_record(["not", "a", "dict"]) is False
    assert attest.verify_record({"mac": 1}) is False
    monkeypatch.setenv(attest.ATTESTATION_KEY_ENV, str(tmp_path / "none.key"))
    assert attest.verify_record({"mac": "00"}) is False


def _request() -> attest.AttestationRequest:
    return attest.AttestationRequest("CI-unit", BASE[:7], ["docs/a.md"], "pytest", 0, 1, 0, "ok")


def test_create_attestation_requires_a_tty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes
) -> None:
    monkeypatch.setattr(attest.sys, "stdin", io.StringIO())
    with pytest.raises(attest.AttestError, match="TTY"):
        attest.create_attestation(_repo(tmp_path), _request())


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_create_attestation_rejects_a_wrong_phrase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes
) -> None:
    monkeypatch.setattr(attest.sys, "stdin", _Tty())
    monkeypatch.setattr(merge, "human_guard", lambda *_args, **_kw: None)  # pyright: ignore[reportUnknownLambdaType]
    with pytest.raises(attest.AttestError, match="mismatch"):
        attest.create_attestation(_repo(tmp_path), _request(), input_fn=lambda _prompt: "nope")


def _attended(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    """Both streams are TTYs; only the given agent markers are set."""
    monkeypatch.setattr(attest.sys, "stdin", _Tty())
    monkeypatch.setattr(attest.sys, "stdout", _Tty())
    for name in merge.AGENT_ENV_MARKERS:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def test_create_attestation_refuses_a_piped_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes
) -> None:
    _attended(monkeypatch)
    monkeypatch.setattr(attest.sys, "stdout", io.StringIO())
    with pytest.raises(attest.AttestError, match="human-only"):
        attest.create_attestation(_repo(tmp_path), _request(), input_fn=lambda _prompt: "x")


def test_create_attestation_refuses_an_agent_in_a_pty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes
) -> None:
    _attended(monkeypatch, CLAUDECODE="1")
    with pytest.raises(attest.AttestError, match="agent marker CLAUDECODE"):
        attest.create_attestation(_repo(tmp_path), _request(), input_fn=lambda _prompt: "x")


def test_create_attestation_has_no_non_interactive_path() -> None:
    assert "interactive" not in inspect.signature(attest.create_attestation).parameters


def test_create_attestation_signs_for_an_attended_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes
) -> None:
    _attended(monkeypatch)
    repo = _repo(tmp_path)
    phrase = f"ATTEST CI-unit {_tree(repo)}"
    path = attest.create_attestation(repo, _request(), input_fn=lambda _prompt: phrase)
    assert attest.verify_record(json.loads(path.read_text(encoding="utf-8")))


def test_create_attestation_refuses_a_tree_the_judge_did_not_see(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes
) -> None:
    _attended(monkeypatch)
    request = attest.AttestationRequest(
        "CI-unit", BASE[:7], [], "pytest", 0, 1, 0, "ok", tree_sha="0" * 40
    )
    with pytest.raises(attest.AttestError, match="index changed"):
        attest.create_attestation(_repo(tmp_path), request, input_fn=lambda _prompt: "x")


def _signed(repo: Path, key: bytes) -> Path:
    _write_attestation(repo, key)
    return attest.attestation_path(repo, "CI-unit")


def test_wrong_key_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: bytes) -> None:
    path = _signed(_repo(tmp_path), key)
    other = tmp_path / "other.key"
    other.write_bytes(b"o" * 32)
    monkeypatch.setenv(attest.ATTESTATION_KEY_ENV, str(other))
    assert not attest.verify_record(json.loads(path.read_text(encoding="utf-8")))


def test_mark_used_keeps_the_record_signed(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    path = _signed(repo, key)
    attest.mark_used(repo, "CI-unit")
    used = json.loads(path.read_text(encoding="utf-8"))
    assert attest.verify_record(used) and attest.is_used(used)


def test_a_replayed_pre_use_copy_is_still_used(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    path = _signed(repo, key)
    original = path.read_bytes()
    attest.mark_used(repo, "CI-unit")
    path.write_bytes(original)
    replayed = json.loads(original)
    assert attest.verify_record(replayed) and attest.is_used(replayed)


def test_mark_used_refuses_an_unsigned_record(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    path = attest.attestation_path(repo, "CI-unit")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"intent_id": "CI-unit", "mac": "00"}), encoding="utf-8")
    with pytest.raises(attest.AttestError, match="unsigned"):
        attest.mark_used(repo, "CI-unit")


# --- intent._attestation_for ------------------------------------------------


def _attestation_for(repo: Path) -> tuple[dict[str, object] | None, str]:
    return intent._attestation_for(repo, _intent(), _head(repo))  # pyright: ignore[reportPrivateUsage]


def test_attestation_absent_is_not_a_problem(tmp_path: Path, key: bytes) -> None:
    assert _attestation_for(_repo(tmp_path)) == (None, "")


@pytest.mark.parametrize("text", ["{not json", "[1, 2]"])
def test_attestation_malformed(tmp_path: Path, key: bytes, text: str) -> None:
    repo = _repo(tmp_path)
    path = attest.attestation_path(repo, "CI-unit")
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    assert _attestation_for(repo) == (None, "attestation malformed")


def test_attestation_with_a_bad_mac(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    _write_attestation(repo, b"x" * 32)
    assert _attestation_for(repo) == (None, "attestation mac invalid")


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"used_commit": "1234567"}, "attestation already used"),
        ({"intent_id": "CI-other"}, "attestation intent mismatch"),
        ({"base_commit": "fffffff"}, "attestation base mismatch"),
        ({"approved_by": " "}, "attestation approver missing"),
        ({"tree_sha": "0" * 40}, "attestation tree mismatch"),
        ({"exit_code": 1}, "attestation judge did not pass"),
        ({"allowed_paths": "docs/a.md"}, "attestation allowed_paths invalid"),
        ({"allowed_paths": ["tests/test_x.py"]}, "attestation allowed_paths invalid"),
    ],
)
def test_attestation_binding_problems(
    tmp_path: Path, key: bytes, overrides: dict[str, object], problem: str
) -> None:
    repo = _repo(tmp_path)
    _write_attestation(repo, key, **overrides)
    assert _attestation_for(repo) == (None, problem)


def test_attestation_with_a_full_cli_base_is_valid(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    _write_attestation(repo, key, base_commit=_head(repo))
    assert _attestation_for(repo)[1] == ""


def test_attestation_base_must_be_a_commit_id_not_a_ref(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    _write_attestation(repo, key, base_commit="HEAD")
    assert _attestation_for(repo) == (None, "attestation base mismatch")


def test_a_replayed_attestation_is_refused(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    path = _signed(repo, key)
    original = path.read_bytes()
    attest.mark_used(repo, "CI-unit")
    assert _attestation_for(repo) == (None, "attestation already used")
    path.write_bytes(original)
    assert _attestation_for(repo) == (None, "attestation already used")


def test_attestation_for_commit_refuses_a_base_head_does_not_descend_from(
    tmp_path: Path, key: bytes
) -> None:
    repo = _repo(tmp_path)
    base = _head(repo)
    run_tool(["git", "checkout", "-q", "--orphan", "other"], cwd=repo, check=True)
    _commit(repo, "-m", "unrelated root")  # distinct message, or it hashes to B itself
    _write_attestation(repo, key, base_commit=base[:7])
    head = _head(repo)
    assert intent._attestation_for_commit(repo, _intent(), head)[0] is None  # pyright: ignore[reportPrivateUsage]


def test_attestation_valid(tmp_path: Path, key: bytes) -> None:
    repo = _repo(tmp_path)
    _write_attestation(repo, key)
    att, problem = _attestation_for(repo)
    assert problem == "" and att is not None and att["intent_id"] == "CI-unit"


# --- intent._waiver_for -----------------------------------------------------


def _waiver(repo: Path, **overrides: object) -> None:
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("x = 1\n", encoding="utf-8")
    digest = hashlib.sha256((repo / "tests" / "t.py").read_bytes()).hexdigest()
    record: dict[str, object] = {
        "adr": "ADR-0037",
        "branch": "wip/unit",
        "kind": "fix",
        "intent_id": "CI-unit",
        "approved_by": ["Owner", "Agent"],
        "allowed_paths": {"tests/t.py": digest},
    }
    record.update(overrides)
    path = repo / ".c5t" / "waivers" / "ADR-0037.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")


def _waiver_for(repo: Path) -> tuple[dict[str, object] | None, str]:
    return intent._waiver_for(repo, _intent())  # pyright: ignore[reportPrivateUsage]


def test_waiver_absent(tmp_path: Path) -> None:
    assert _waiver_for(_repo(tmp_path)) == (None, "")


@pytest.mark.parametrize("text", ["{not json", "[1]"])
def test_waiver_malformed(tmp_path: Path, text: str) -> None:
    repo = _repo(tmp_path)
    path = repo / ".c5t" / "waivers" / "ADR-0037.json"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    assert _waiver_for(repo) == (None, "waiver malformed")


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"adr": "ADR-0001"}, "waiver ADR mismatch"),
        ({"branch": "other"}, "waiver branch/kind mismatch"),
        ({"intent_id": "CI-other"}, "waiver intent mismatch"),
        ({"approved_by": ["Owner"]}, "waiver approvers missing"),
        ({"allowed_paths": {}}, "waiver paths missing"),
        ({"allowed_paths": {"tests/t.py": 1}}, "waiver path malformed"),
        ({"allowed_paths": {"tests/gone.py": "0" * 64}}, "waiver hash mismatch: tests/gone.py"),
        ({"allowed_paths": {"tests/t.py": "0" * 64}}, "waiver hash mismatch: tests/t.py"),
    ],
)
def test_waiver_binding_problems(
    tmp_path: Path, overrides: dict[str, object], problem: str
) -> None:
    repo = _repo(tmp_path)
    _waiver(repo, **overrides)
    assert _waiver_for(repo) == (None, problem)


def test_waiver_valid(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _waiver(repo)
    waiver, problem = _waiver_for(repo)
    assert problem == "" and waiver is not None


# --- intent._step_existing_tests ---------------------------------------------

Violations = list[dict[str, str]]


def _ctx(kind: str = "fix", *, judge_mode: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        intent=_intent(kind),
        repo=Path("."),
        base_sha=BASE,
        judge_mode=judge_mode,
        attestation=None,
        waiver=None,
    )


def _step(
    monkeypatch: pytest.MonkeyPatch,
    ctx: SimpleNamespace,
    *,
    violations: Violations,
    attestation: tuple[dict[str, object] | None, str] = (None, ""),
    waiver: tuple[dict[str, object] | None, str] = (None, ""),
) -> intent.VerifyOutcome | None:
    def found(_repo: Path, _base: str) -> Violations:
        return list(violations)

    monkeypatch.setattr(intent, "_test_violations", found)
    monkeypatch.setattr(intent, "_test_violations_index", found)
    monkeypatch.setattr(intent, "_attestation_for", lambda *_args: attestation)  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(intent, "_waiver_for", lambda *_args: waiver)  # pyright: ignore[reportUnknownLambdaType]
    return intent._step_existing_tests(cast(intent._FixContext, ctx))  # pyright: ignore[reportPrivateUsage]


TEST = {"path": "tests/test_a.py"}


def test_step_skips_non_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _step(monkeypatch, _ctx("feature"), violations=[TEST]) is None


def test_step_invalid_attestation(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _step(monkeypatch, _ctx(), violations=[], attestation=(None, "attestation malformed"))
    assert outcome is not None and outcome.reason == "attestation_invalid"


def test_step_binds_a_valid_attestation(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(judge_mode=True)
    att: dict[str, object] = {"intent_id": "CI-unit"}
    assert _step(monkeypatch, ctx, violations=[], attestation=(att, "")) is None
    assert ctx.attestation == att


def test_step_ignores_judge_surface_violations(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (
        _step(monkeypatch, _ctx(), violations=[{"path": "src/c5t/verification/loop/gate.py"}])
        is None
    )


def test_step_invalid_waiver(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _step(monkeypatch, _ctx(), violations=[TEST], waiver=(None, "waiver malformed"))
    assert outcome is not None and outcome.reason == "waiver_invalid"


def test_step_waiver_covers_every_violation(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    waiver: dict[str, object] = {"allowed_paths": {"tests/test_a.py": "h"}}
    assert _step(monkeypatch, ctx, violations=[TEST], waiver=(waiver, "")) is None
    assert ctx.waiver == waiver


def test_step_waiver_covers_only_some(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    other = {"path": "tests/test_b.py"}
    waiver: dict[str, object] = {"allowed_paths": {"tests/test_a.py": "h"}}
    outcome = _step(monkeypatch, ctx, violations=[TEST, other], waiver=(waiver, ""))
    assert outcome is not None and outcome.reason == "existing_test_modified"
    assert outcome.event == {"reason": "existing_test_modified", "violations": [other]}
    assert ctx.waiver is None


def test_step_without_waiver_reports_the_violation(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _step(monkeypatch, _ctx(), violations=[TEST])
    assert outcome is not None and outcome.reason == "existing_test_modified"


# --- intent._attestation_commit_check ----------------------------------------


def _commit_check(
    monkeypatch: pytest.MonkeyPatch,
    *,
    consumed: bool = True,
    found: tuple[dict[str, object] | None, str] = ({"allowed_paths": []}, ""),
    paths_problem: str | None = None,
    mark_error: Exception | None = None,
) -> intent.CheckResult | None:
    def mark_used(_repo: Path, _intent_id: str) -> None:
        if mark_error is not None:
            raise mark_error

    monkeypatch.setattr(intent, "_attestation_consumed", lambda *_args: consumed)  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(intent, "_rev_parse", lambda *_args: BASE)  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(intent, "_attestation_for_commit", lambda *_args: found)  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(intent, "_attestation_paths_problem", lambda *_args: paths_problem)  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(intent.attest_module, "mark_used", mark_used)
    conn = cast(intent.sqlite3.Connection, None)
    return intent._attestation_commit_check(conn, _intent(), repo=Path("."))  # pyright: ignore[reportPrivateUsage]


def test_commit_check_skips_an_unconsumed_attestation(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _commit_check(monkeypatch, consumed=False) is None


@pytest.mark.parametrize(
    ("found", "reason"),
    [
        ((None, ""), "attestation missing"),
        ((None, "attestation tree mismatch"), "attestation tree mismatch"),
    ],
)
def test_commit_check_denies_without_an_attestation(
    monkeypatch: pytest.MonkeyPatch, found: tuple[dict[str, object] | None, str], reason: str
) -> None:
    result = _commit_check(monkeypatch, found=found)
    assert result is not None and not result.allowed and result.reason == reason


def test_commit_check_denies_an_uncovered_path(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _commit_check(monkeypatch, paths_problem="attestation does not cover staged path x")
    assert result is not None and not result.allowed and "does not cover" in result.reason


def test_commit_check_denies_when_it_cannot_consume(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _commit_check(monkeypatch, mark_error=attest.AttestError("unsigned"))
    assert result is not None and not result.allowed and "could not be consumed" in result.reason


def test_commit_check_accepts_and_consumes(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _commit_check(monkeypatch)
    assert result is not None and result.allowed and "accepted" in result.reason


# --- B2: archived waiver, pytest config surface ------------------------------


@pytest.mark.parametrize(
    ("status", "reason"),
    [({"status": "consumed"}, "existing_test_modified"), ({}, "waiver_invalid")],
)
def test_an_archived_waiver_no_longer_speaks_for_a_later_fix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: dict[str, object],
    reason: str,
) -> None:
    repo = _repo(tmp_path)
    _waiver(repo, intent_id="CI-0bd2ef4cd6a7", **status)
    ctx = _ctx()
    ctx.repo = repo
    monkeypatch.setattr(intent, "_test_violations", lambda *_args: [{"path": "tests/t.py"}])  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(intent, "_attestation_for", lambda *_args: (None, ""))  # pyright: ignore[reportUnknownLambdaType]
    outcome = intent._step_existing_tests(cast(intent._FixContext, ctx))  # pyright: ignore[reportPrivateUsage]
    assert outcome is not None and outcome.reason == reason


@pytest.mark.parametrize(
    "path",
    [
        "pytest.toml",
        ".pytest.toml",
        ".pytest.ini",
        "sub/pytest.toml",
        "sub/.pytest.toml",
        "sub/pytest.ini",
        "sub/.pytest.ini",
        "sub/pyproject.toml",
        "a/b/tox.ini",
        "sub/setup.cfg",
    ],
)
def test_every_pytest_config_file_is_judge_surface(path: str) -> None:
    assert intent._is_judge_surface(path)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    "path",
    [
        "src/c5t/verification/loop/attest.py",
        "src/c5t/verification/loop/merge.py",
        "src/c5t/verification/loop/paths.py",
        "src/c5t/verification/loop/db.py",
    ],
)
def test_attestation_code_is_judge_surface(path: str) -> None:
    assert intent._is_judge_surface(path)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    "path",
    [
        "src/c5t/verification/loop/cli.py",
        "src/c5t/verification/loop/intent_cli.py",
        "src/c5t/verification/loop/policy.py",
        "src/c5t/verification/loop/receipt_schema.py",
        "src/c5t/verification/loop/packs_env.py",
        "HARNESS_GATES.yaml",
        "tools/c5t_hook.py",
        ".pre-commit-config.yaml",
        ".claude/settings.json",
    ],
)
def test_commands_policy_gate_config_and_hook_wiring_are_judge_surface(path: str) -> None:
    assert intent._is_judge_surface(path)  # pyright: ignore[reportPrivateUsage]


def test_a_doc_named_like_a_config_is_not_judge_surface() -> None:
    assert not intent._is_judge_surface("docs/pytest.ini.md")  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    "path",
    [
        "c5t/intent.py",
        r"SRC\C5T\Verification\Loop\intent_judge.py",
        "./src/c5t/verification/loop/judge_entry.py",
        "src/c5t/core/git.py",
        "src/c5t/verification/packs/control/kalman.py",
        "src/c5t/execution/hook/__init__.py",
    ],
)
def test_relocated_verification_paths_remain_protected(path: str) -> None:
    from c5t.verification.loop import attest

    assert intent._is_judge_surface(path)
    assert attest.forbidden_path(path)
