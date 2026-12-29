"""Minimal Verifier: it only MEASURES; the core decides PASS/FAIL/INDETERMINATE.

Criteria come from the BASE commit (raw bytes, hashed as-is) and so does the
verifier script. Artifacts come from the staged tree (S) and are handed to the
verifier through ``C5T_ARTIFACT_ROOT`` only. S is never on ``sys.path``, never
the cwd, and the environment is an allowlist: a malicious ``json.py`` in S cannot
be imported and host secrets do not reach the child.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import IO, Final, cast

from c5t.core.git import run_git
from c5t.core.process import run_tool, start_tool
from c5t.verification.loop import packs_env, receipt_schema
from c5t.verification.loop.judge_winjob import WindowsJob, taskkill_path

CRITERIA_PATH: Final[str] = ".c5t/criteria.toml"
PROTOCOL: Final[int] = 1
MAX_STDOUT: Final[int] = 1 << 20
COMPARATORS: Final[frozenset[str]] = frozenset({"<=", ">=", "==", "within"})
PASS: Final[str] = "PASS"  # noqa: S105 - verdict label, not a credential
FAIL: Final[str] = "FAIL"
INDETERMINATE: Final[str] = "INDETERMINATE"
SKIPPED: Final[str] = "SKIPPED"
VERDICTS: Final[tuple[str, ...]] = (PASS, FAIL, INDETERMINATE, SKIPPED)
SKIP_REASONS: Final[frozenset[str]] = frozenset({"missing_tool", "tool_missing", "license_missing"})
# Annex A evidence layers: 1 units, 2 symbolic, 3 theorem, 4 code<->equation,
# 5a regression/gates, 5b residual against measured data; "" = not assigned yet.
LAYERS: Final[tuple[str, ...]] = ("", "1", "2", "3", "4", "5a", "5b")
ALLOWED_ENV: Final[frozenset[str]] = frozenset(
    {
        "APPDATA",
        "COMSPEC",
        "CI",
        "HOME",
        "LOCALAPPDATA",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATH",
        "PATHEXT",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "WINDIR",
    }
)


class VerifierError(Exception):
    """A criteria or execution error that must stop the measurement."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason


@dataclass(frozen=True)
class Criterion:
    criterion_id: str
    metric: str
    unit: str
    comparator: str
    target: float
    tolerance: float
    method: str
    optional: bool = False
    claim_id: str = ""
    claim: str = ""
    layer: str = ""
    setup: Mapping[str, object] = field(default_factory=dict[str, object])
    origin: str = ""  # where the target number comes from


@dataclass(frozen=True)
class VerifierSpec:
    argv: tuple[str, ...]
    timeout_s: float


@dataclass(frozen=True)
class Criteria:
    criteria: tuple[Criterion, ...]
    verifiers: dict[str, VerifierSpec]
    sha256: str


@dataclass(frozen=True)
class Measurement:
    criterion_id: str
    value: float | None
    unit: str | None
    rc: int | None
    duration_s: float
    reason: str = ""
    status: str = ""
    tool_version: str = ""


@dataclass(frozen=True)
class CriterionResult:
    criterion_id: str
    verdict: str
    measurement: Measurement


def canonical_bytes(obj: object) -> bytes:
    """The one serialization that is hashed: sorted keys, no whitespace, ASCII, no NaN."""
    text = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return text.encode("ascii")


@dataclass(frozen=True)
class Receipt:
    criteria_sha: str
    aggregate: str
    entries: tuple[dict[str, object], ...] = field(default_factory=tuple)
    input_sha256: str = ""

    def canonical(self) -> dict[str, object]:
        """The hashed part: no wall-clock, no temp paths (see ``receipt_schema``)."""
        return {
            "schema_version": receipt_schema.SCHEMA_VERSION,
            "verifier_protocol": PROTOCOL,
            "criteria_sha": self.criteria_sha,
            "input_sha256": self.input_sha256,
            "results": [dict(entry) for entry in self.entries],
            "aggregate": self.aggregate,
        }

    def to_bytes(self) -> bytes:
        return canonical_bytes(self.canonical())

    def to_event(self) -> dict[str, object]:
        """Shape merged into the ``verified``/``failed`` event next to judge_meta."""
        event = self.canonical()
        event["receipt_sha256"] = hashlib.sha256(self.to_bytes()).hexdigest()
        return event


def _git_bytes(repo: Path, *args: str) -> bytes:
    done = run_git([*args], cwd=repo, capture_output=True, check=False, timeout=120)
    if done.returncode != 0:
        raise VerifierError("git_failed", f"git {args[0]} failed: {done.stderr[:500]!r}")
    return done.stdout


def load_criteria(repo: Path, ref: str) -> Criteria:
    """Read ``.c5t/criteria.toml`` from ``ref``; hash the RAW bytes, never normalized."""
    exists = run_git(
        ["cat-file", "-e", f"{ref}:{CRITERIA_PATH}"],
        cwd=repo,
        capture_output=True,
        check=False,
        timeout=120,
    )
    if exists.returncode != 0:
        return Criteria((), {}, "")
    raw = _git_bytes(repo, "cat-file", "blob", f"{ref}:{CRITERIA_PATH}")
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VerifierError("criteria_invalid", f"criteria is not UTF-8: {exc}") from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise VerifierError("criteria_invalid", f"criteria is not TOML: {exc}") from exc
    return _parse_criteria(cast(dict[str, object], data), digest)


def _finite(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise VerifierError("criteria_invalid", f"{field_name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise VerifierError("criteria_invalid", f"{field_name} must be finite")
    return number


def _positive(value: object, field_name: str) -> float:
    number = _finite(value, field_name)
    if number <= 0:
        raise VerifierError("criteria_invalid", f"{field_name} must be > 0")
    return number


def _text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VerifierError("criteria_invalid", f"{field_name} must be a non-empty string")
    return value


def _optional_text(table: Mapping[str, object], key: str) -> str:
    return _text(table[key], key) if key in table else ""


def _parse_setup(raw: object) -> dict[str, object]:
    """The inputs a criterion declares; the verifier must echo exactly these."""
    setup = cast(dict[str, object], raw) if isinstance(raw, dict) else {}
    if not setup:
        raise VerifierError("criteria_invalid", "setup must be a non-empty table")
    for name, value in setup.items():
        if not isinstance(value, (str, bool)):
            _finite(value, f"setup.{name}")
    return setup


def _same_setup(declared: Mapping[str, object], ran: object) -> bool:
    if not isinstance(ran, dict):
        return False
    got = cast(dict[str, object], ran)
    return got.keys() == declared.keys() and all(
        got[name] == value and isinstance(got[name], bool) == isinstance(value, bool)
        for name, value in declared.items()
    )


def _parse_verifiers(raw: object) -> dict[str, VerifierSpec]:
    if not isinstance(raw, dict):
        raise VerifierError("criteria_invalid", "verifiers must be a table")
    specs: dict[str, VerifierSpec] = {}
    for name, value in cast(dict[object, object], raw).items():
        key = _text(str(name), "verifier name")
        table = cast(dict[str, object], value) if isinstance(value, dict) else {}
        argv_raw = table.get("argv")
        parts = cast(list[object], argv_raw) if isinstance(argv_raw, list) else []
        if not parts or not all(isinstance(item, str) and item for item in parts):
            raise VerifierError("criteria_invalid", f"verifier {key} needs a non-empty argv")
        if "timeout_s" not in table:
            raise VerifierError("criteria_invalid", f"verifier {key} needs timeout_s")
        specs[key] = VerifierSpec(
            tuple(cast(list[str], parts)), _positive(table.get("timeout_s"), "timeout_s")
        )
    return specs


def _parse_criterion(raw: object, verifiers: Mapping[str, VerifierSpec]) -> Criterion:
    table = cast(dict[str, object], raw) if isinstance(raw, dict) else {}
    comparator = _text(table.get("comparator"), "comparator")
    if comparator not in COMPARATORS:
        raise VerifierError("criteria_invalid", f"unsupported comparator: {comparator}")
    method = _text(table.get("method"), "method")
    if method not in verifiers:
        raise VerifierError("criteria_invalid", f"method {method} has no [verifiers.{method}]")
    tolerance_raw = table.get("tolerance")
    if tolerance_raw is None:
        if comparator == "within":
            raise VerifierError("criteria_invalid", "within requires tolerance >= 0")
        tolerance = 0.0
    else:
        tolerance = _finite(tolerance_raw, "tolerance")
        if tolerance < 0:
            raise VerifierError("criteria_invalid", "tolerance must be >= 0")
    layer = table.get("layer", "")
    if layer not in LAYERS:
        raise VerifierError("criteria_invalid", f"unknown layer: {layer!r}")
    origin = table.get("origin", "")
    if origin not in ("", *receipt_schema.ORIGINS):
        raise VerifierError("criteria_invalid", f"unknown origin: {origin!r}")
    return Criterion(
        criterion_id=_text(table.get("id"), "id"),
        metric=_text(table.get("metric"), "metric"),
        unit=_text(table.get("unit"), "unit"),
        comparator=comparator,
        target=_finite(table.get("target"), "target"),
        tolerance=tolerance,
        method=method,
        optional=table.get("optional") is True,  # "false" or 1 must not allow a skip
        claim_id=_optional_text(table, "claim_id"),
        claim=_optional_text(table, "claim"),
        layer=str(layer),
        setup=_parse_setup(table["setup"]) if "setup" in table else {},
        origin=str(origin),
    )


def _parse_criteria(data: dict[str, object], digest: str) -> Criteria:
    verifiers = _parse_verifiers(data.get("verifiers"))
    raw = data.get("criteria", [])
    if not isinstance(raw, list):
        raise VerifierError("criteria_invalid", "criteria must be an array of tables")
    criteria = tuple(
        _parse_criterion(cast(dict[str, object], entry), verifiers)
        for entry in cast(list[object], raw)
    )
    seen: set[str] = set()
    for criterion in criteria:
        if criterion.criterion_id in seen:
            raise VerifierError(
                "criteria_invalid", f"duplicate criterion id: {criterion.criterion_id}"
            )
        seen.add(criterion.criterion_id)
    return Criteria(criteria, verifiers, digest)


def _compare(criterion: Criterion, value: float) -> bool:
    if criterion.comparator == "<=":
        return value <= criterion.target
    if criterion.comparator == ">=":
        return value >= criterion.target
    if criterion.comparator == "==":
        return value == criterion.target
    return abs(value - criterion.target) <= criterion.tolerance


def evaluate(criterion: Criterion, measurement: Measurement) -> str:
    """The core decides the verdict; a pack-reported status can only DOWNGRADE it."""
    if measurement.reason in SKIP_REASONS and criterion.optional:
        return SKIPPED
    if measurement.status == FAIL:
        return FAIL
    if measurement.reason or measurement.value is None or measurement.status not in {"", PASS}:
        return INDETERMINATE
    return PASS if _compare(criterion, measurement.value) else FAIL


def aggregate(results: Sequence[CriterionResult]) -> str:
    """Any FAIL => FAIL; INDETERMINATE without FAIL => FAIL; zero criteria => FAIL."""
    if not results:
        return FAIL
    verdicts = {result.verdict for result in results}
    if FAIL in verdicts or INDETERMINATE in verdicts:
        return FAIL
    if PASS not in verdicts:
        return FAIL
    return PASS


# --- external execution -----------------------------------------------------


def _kill_tree(process: subprocess.Popen[bytes], job: WindowsJob | None) -> None:
    if os.name == "nt":
        _kill_tree_windows(process, job)
    else:
        _kill_tree_posix(process)


def _kill_tree_windows(process: subprocess.Popen[bytes], job: WindowsJob | None) -> None:
    if job is not None:
        try:
            job.terminate()
            return
        except OSError:
            pass
    run_tool(
        [taskkill_path(), "/PID", str(process.pid), "/T", "/F"],
        capture_output=True,
        check=False,
        timeout=5,
    )


def _kill_tree_posix(process: subprocess.Popen[bytes]) -> None:
    sigkill = getattr(signal, "SIGKILL", None)
    killpg = getattr(os, "killpg", None)
    if killpg is not None and sigkill is not None:
        try:
            killpg(process.pid, sigkill)
            return
        except ProcessLookupError:
            return
        except OSError:
            pass
    process.kill()


def _is_python(tool: str) -> bool:
    name = Path(tool).name.lower()
    return name.startswith("python") or name == "py.exe"


def _split_interpreter(parts: Sequence[str], base_root: Path) -> tuple[list[str], str, list[str]]:
    """Split interpreter arguments into (pre-script flags, script, post-script args).

    ``-c CODE`` and ``-m MODULE`` run code, not a file: they keep their exact argv and
    the script is "" (nothing to rebase). A bare path is looked up in the BASE tree only,
    so a branch file that exists only in the worktree can never be executed.
    """
    flags: list[str] = []
    index = 0
    while index < len(parts):
        part = parts[index]
        if part in {"-c", "-m"}:
            flags.append(part)
            rest = list(parts[index + 1 :])
            return flags, "", rest
        if part.startswith("-"):
            flags.append(part)
            index += 1
            continue
        candidate = base_root / part
        return flags, (str(candidate) if candidate.is_file() else part), list(parts[index + 1 :])
    return flags, "", []


def _expand(argv: Sequence[str]) -> list[str]:
    """``{python}`` is this interpreter; ``{packs_python:<lock sha>}`` the pinned packs env."""
    try:
        return [sys.executable if p == "{python}" else packs_env.resolve(p) or p for p in argv]
    except packs_env.PacksEnvError as exc:
        raise VerifierError(exc.reason, exc.detail) from exc


def _resolve_verifier_tool(tool: str, base_root: Path) -> str:
    candidate = Path(tool)
    if not candidate.is_absolute():
        candidate = base_root / candidate
    if candidate.is_file():
        resolved = str(candidate)
    elif "/" not in tool and "\\" not in tool and not Path(tool).suffix:
        # A bare tool name ("python", "node", "pnpm") comes from PATH. A script name
        # ("verifier.py") never does: it must exist in the BASE tree.
        resolved = shutil.which(tool) or ""
    else:
        resolved = ""
    if not resolved:
        raise VerifierError("missing_tool", f"verifier not found: {tool}")
    return resolved


def _resolve_argv(argv: Sequence[str], base_root: Path) -> tuple[str, ...]:
    """Resolve interpreter and script from the BASE tree; never from the branch."""
    parts = _expand(argv)
    resolved = _resolve_verifier_tool(parts[0], base_root)
    if Path(resolved).suffix.lower() in {".cmd", ".bat"}:
        return ("cmd.exe", "/d", "/s", "/c", resolved, *parts[1:])
    if not _is_python(resolved):
        return (resolved, *parts[1:])
    flags, script, rest = _split_interpreter(parts[1:], base_root)
    # -P keeps the script's directory off sys.path; -I would also wipe PYTHONPATH (-E),
    # which is how the base package stays importable. PYTHONSAFEPATH=1 backs it in the env.
    if "-P" not in flags and "-I" not in flags:
        flags.insert(0, "-P")
    return (resolved, *flags, *([script] if script else []), *rest)


def _env(base_root: Path, artifacts_root: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key in ALLOWED_ENV}
    env.update(
        {
            "C5T_ARTIFACT_ROOT": str(artifacts_root),
            "C5T_VERIFIER_PROTOCOL": str(PROTOCOL),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONPATH": str(base_root),
            "PYTHONSAFEPATH": "1",
        }
    )
    return env


def _read_capped(stream: IO[bytes]) -> tuple[bytes, bool]:
    stream.seek(0)
    data = stream.read(MAX_STDOUT + 1)
    return data[:MAX_STDOUT], len(data) > MAX_STDOUT


def _measurement_job(process: subprocess.Popen[bytes]) -> WindowsJob | None:
    job: WindowsJob | None = None
    if os.name == "nt":
        try:
            job = WindowsJob(process)
        except OSError:
            job = None
    return job


def _wait_for_measurement(
    process: subprocess.Popen[bytes], job: WindowsJob | None, timeout_s: float
) -> bool:
    timed_out = False
    try:
        process.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(process, job)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=10)
    finally:
        if job is not None:
            # Kill leftovers and wait for the whole tree before the cwd is removed.
            job.terminate()
            job.wait()
            job.close()
        elif os.name != "nt":
            # Parity with the gate: leftovers in the process group die on normal exit too.
            _kill_tree(process, None)
    return timed_out


def _spawn(
    argv: tuple[str, ...], base_root: Path, artifacts_root: Path, timeout_s: float
) -> tuple[int | None, bytes, str, float]:
    """Run one verifier; return (rc, stdout, reason, duration_s)."""
    started = time.monotonic()
    with (
        tempfile.TemporaryFile() as out_file,
        tempfile.TemporaryFile() as err_file,
        tempfile.TemporaryDirectory(prefix="c5t-verify-cwd-") as cwd,
    ):
        kwargs: dict[str, object] = {
            "cwd": cwd,
            "env": _env(base_root, artifacts_root),
            "stdout": out_file,
            "stderr": err_file,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        try:
            process = start_tool(list(argv), **kwargs)  # type: ignore[arg-type]
        except OSError as exc:
            elapsed = round(time.monotonic() - started, 3)
            return None, b"", f"missing_tool: {exc}", elapsed
        job = _measurement_job(process)
        timed_out = _wait_for_measurement(process, job, timeout_s)
        elapsed = round(time.monotonic() - started, 3)
        stdout, truncated = _read_capped(out_file)
        if timed_out:
            return None, stdout, "timeout", elapsed
        if truncated:
            # A capped read cannot be trusted: report the cap, not the (unreliable) rc.
            return process.returncode, stdout, "stdout_too_large", elapsed
        return process.returncode, stdout, "", elapsed


def _load_payload(raw: bytes) -> dict[str, object] | None:
    try:
        payload = json.loads(raw.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return cast(dict[str, object], payload) if isinstance(payload, dict) else None


def _pack_text(table: Mapping[str, object] | None, key: str) -> str:
    value = None if table is None else table.get(key)
    return value if isinstance(value, str) else ""


def _pack_status(table: Mapping[str, object] | None) -> tuple[str, str]:
    """(status, reason) as the pack reported them; ``evaluate`` only lets them downgrade."""
    if table is None or table.get("status") is None:
        return "", ""
    status = _pack_text(table, "status")
    if status not in VERDICTS:
        return "", "status_invalid"
    if status in {INDETERMINATE, SKIPPED}:
        reason = _pack_text(table, "reason")
        return status, reason if reason in SKIP_REASONS else f"pack_{status.lower()}"
    if status == FAIL:  # the prefix keeps a pack FAIL reason from ever reading as a skip reason
        text = _pack_text(table, "reason").encode("ascii", "backslashreplace").decode("ascii")
        return status, f"pack_fail:{text}"[:200]
    return status, ""


def _parse_payload(
    table: Mapping[str, object] | None, criterion: Criterion
) -> tuple[float | None, str | None, str]:
    if table is None:
        return None, None, "json_invalid"
    if criterion.setup and not _same_setup(criterion.setup, table.get("setup")):
        return None, None, "setup_mismatch"  # input gate: it measured something else
    if "value" not in table:
        return None, None, "value_missing"
    value = table["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, None, "value_invalid"
    number = float(value)
    if not math.isfinite(number):
        return None, None, "value_not_finite"
    unit = table.get("unit")
    if not isinstance(unit, str):
        return None, None, "unit_missing"
    if unit != criterion.unit:
        return None, unit, "unit_mismatch"
    return number, unit, ""


def measure(
    criterion: Criterion,
    spec: VerifierSpec,
    *,
    base_root: Path,
    artifacts_root: Path,
) -> Measurement:
    """Run the verifier and turn its output into a Measurement; never a verdict."""
    try:
        argv = _resolve_argv(spec.argv, base_root)
    except VerifierError as exc:
        return Measurement(criterion.criterion_id, None, None, None, 0.0, exc.reason)
    rc, raw, reason, elapsed = _spawn(argv, base_root, artifacts_root, spec.timeout_s)
    if reason:
        return Measurement(criterion.criterion_id, None, None, rc, elapsed, reason)
    table = _load_payload(raw)
    status, status_reason = _pack_status(table)
    version = _pack_text(table, "tool_version")
    if rc != 0:
        # A nonzero rc never PASSes; a pack-reported FAIL stays FAIL, with its value and reason.
        reason = status_reason or "rc_nonzero"
        val, unit, _ = _parse_payload(table, criterion) if status == FAIL else (None, None, "")
        return Measurement(criterion.criterion_id, val, unit, rc, elapsed, reason, status, version)
    value, unit, reason = _parse_payload(table, criterion)
    reason = reason or status_reason
    value = None if reason and status != FAIL else value
    return Measurement(criterion.criterion_id, value, unit, rc, elapsed, reason, status, version)


@contextmanager
def base_tree(repo: Path, ref: str) -> Generator[Path, None, None]:
    """Materialize the base commit in a throwaway worktree; never the branch tree."""
    temp = Path(tempfile.mkdtemp(prefix="c5t-verify-base-"))
    tree = temp / "tree"
    try:
        done = run_git(
            ["worktree", "add", "--detach", str(tree), ref],
            cwd=repo,
            capture_output=True,
            check=False,
            timeout=120,
        )
        if done.returncode != 0:
            raise VerifierError(
                "base_unavailable", f"git worktree add failed: {done.stderr[:500]!r}"
            )
        yield tree
    finally:
        run_git(
            ["worktree", "remove", "--force", str(tree)],
            cwd=repo,
            capture_output=True,
            check=False,
            timeout=120,
        )
        run_git(["worktree", "prune"], cwd=repo, capture_output=True, check=False, timeout=60)
        shutil.rmtree(temp, ignore_errors=True)


def tree_sha256(root: Path) -> str:
    """Content hash of the measured input: sorted relative paths and bytes, ``.git`` skipped.

    Links are hashed as their target text, never followed: the tree comes from the branch.
    """
    digest = hashlib.sha256()
    for rel, path in sorted((p.relative_to(root).as_posix(), p) for p in root.rglob("*")):
        if ".git" in rel.split("/"):
            continue
        if path.is_symlink():
            data = os.readlink(path).encode("utf-8")
        elif path.is_file():
            data = path.read_bytes()
        else:
            continue
        digest.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def _criterion_sha(criterion: Criterion, spec: VerifierSpec) -> str:
    bound = {"criterion": asdict(criterion), "argv": list(spec.argv), "timeout_s": spec.timeout_s}
    return hashlib.sha256(canonical_bytes(bound)).hexdigest()


def _toolchain_sha(spec: VerifierSpec, base_root: Path) -> str:
    """Declared argv plus the BYTES of every resolved file (never its temp path)."""
    digest = hashlib.sha256(canonical_bytes(list(spec.argv)))
    try:
        resolved = _resolve_argv(spec.argv, base_root)
    except VerifierError:
        return digest.hexdigest()  # tool missing: only the declared argv is bound
    if _is_python(resolved[0]):
        digest.update(sys.version.encode("utf-8"))
    for part in resolved:
        path = Path(part)
        if path.is_absolute() and path.is_file():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _reproduce(spec: VerifierSpec) -> str:
    """Placeholders, not temp paths, keep the receipt bytes stable across runs."""
    argv = ["python" if part == "{python}" else part for part in spec.argv]
    return f"cd <base_tree> && C5T_ARTIFACT_ROOT=<input_tree> {shlex.join(argv)}"


def _entry(
    criterion: Criterion, spec: VerifierSpec, measurement: Measurement, verdict: str, base: Path
) -> dict[str, object]:
    """One receipt row (Annex A fields). No duration: wall-clock never enters the hash."""
    return {
        "criterion_id": criterion.criterion_id,
        "claim_id": criterion.claim_id or criterion.criterion_id,
        "claim": criterion.claim,
        "layer": criterion.layer,
        "method": criterion.method,
        "tool_version": measurement.tool_version,
        "argv": list(spec.argv),
        "rc": measurement.rc,
        "value": measurement.value,
        "unit": measurement.unit,
        "status": measurement.status,
        "verdict": verdict,
        "reason": measurement.reason,
        "origin": criterion.origin,
        "criterion_sha256": _criterion_sha(criterion, spec),
        "toolchain_sha256": _toolchain_sha(spec, base),
        "reproduce": _reproduce(spec),
    }


def run(criteria: Criteria, *, base_root: Path, artifacts_root: Path) -> Receipt:
    """Measure every criterion; the aggregate is the core's decision."""
    input_sha = tree_sha256(artifacts_root)  # what was handed in, before anything runs
    entries: list[dict[str, object]] = []
    results: list[CriterionResult] = []
    for criterion in criteria.criteria:
        spec = criteria.verifiers[criterion.method]
        measurement = measure(criterion, spec, base_root=base_root, artifacts_root=artifacts_root)
        verdict = evaluate(criterion, measurement)
        results.append(CriterionResult(criterion.criterion_id, verdict, measurement))
        entries.append(_entry(criterion, spec, measurement, verdict, base_root))
    return Receipt(criteria.sha256, aggregate(results), tuple(entries), input_sha)
