"""Constants, errors and records of ChangeIntent.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import builtins
import re
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import ClassVar, Final

__all__ = [
    "ANTIGAMING_HELD",
    "EDIT_TOOLS",
    "EDIT_TOOLS_BY_HOST",
    "EXTERNAL_REF_ACTION",
    "EXTERNAL_REF_KEY",
    "EXTERNAL_REF_MAX_LENGTH",
    "EXTERNAL_REF_PATH",
    "EXTERNAL_REF_PROVIDER",
    "EXTERNAL_REF_SOURCES",
    "HOOK_HOSTS",
    "INDETERMINATE",
    "INTENT_LIST_DEFAULT_LIMIT",
    "INTENT_LIST_MAX_LIMIT",
    "JUDGE_CUTOFF_SHA",
    "JUDGE_SURFACE",
    "KINDS",
    "LAUNCHER_SHA256",
    "MAX_LIFECYCLE_TEXT",
    "MERGEABLE_KINDS",
    "READ_ONLY_TOOLS_BY_HOST",
    "READ_TOOLS",
    "RISKS",
    "SHELL_TOOLS",
    "SHELL_TOOLS_BY_HOST",
    "STATUSES",
    "TEST_TIMEOUT_S",
    "_BUILTIN_NAMES",
    "_ENCODED_CONTROL",
    "_JUDGE_KINDS",
    "_METRIC_KINDS",
    "_REQUIRES_HYPOTHESIS",
    "_REQUIRES_TESTS",
    "_RESERVED_NAMES",
    "_RUNNER",
    "_VERIFY_ACTIONS",
    "BaseProbeMissing",
    "CheckResult",
    "ConfigError",
    "ExternalRefSetResult",
    "GitError",
    "Intent",
    "IntentConflict",
    "IntentError",
    "IntentEventRecord",
    "IntentNotFound",
    "IntentNote",
    "IntentPage",
    "IntentScopeError",
    "IntentSpec",
    "IntentStatusError",
    "IntentValidationError",
    "IntentVerificationError",
    "InvalidExternalRef",
    "MergeCheckResult",
    "PackagePlan",
    "Proof",
    "VerifyOutcome",
    "VerifyResult",
    "_FixContext",
]

LAUNCHER_SHA256: Final[str] = "611a72650757136eba531426dcd0244e268c9686fb9c7fd1d38889446723f0f2"
KINDS: Final[frozenset[str]] = frozenset(
    {"fix", "physics", "perf", "feature", "refactor", "chore", "spike"}
)
MERGEABLE_KINDS: Final[frozenset[str]] = KINDS - {"spike"}
RISKS: Final[frozenset[str]] = frozenset({"low", "medium", "high"})
STATUSES: Final[frozenset[str]] = frozenset(
    {"open", "verified", "failed", "superseded", "canceled"}
)
MAX_LIFECYCLE_TEXT: Final[int] = 2000
EXTERNAL_REF_ACTION: Final[str] = "external_ref_set"
EXTERNAL_REF_PROVIDER: Final[str] = "linear"
EXTERNAL_REF_SOURCES: Final[frozenset[str]] = frozenset({"human", "cli"})
EXTERNAL_REF_MAX_LENGTH: Final[int] = 1500
EXTERNAL_REF_KEY: Final[re.Pattern[str]] = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
EXTERNAL_REF_PATH: Final[re.Pattern[str]] = re.compile(
    r"^/[^/]+/issue/([A-Za-z][A-Za-z0-9]+-\d+)(?:/[^/?#]+)?$"
)
_ENCODED_CONTROL: Final[re.Pattern[str]] = re.compile(r"%(?:0[0-9a-f]|1[0-9a-f]|7f)")
_VERIFY_ACTIONS: Final[tuple[str, ...]] = ("verified", "failed", "verify_error")
INTENT_LIST_DEFAULT_LIMIT: Final[int] = 50
INTENT_LIST_MAX_LIMIT: Final[int] = 500
JUDGE_CUTOFF_SHA: Final[str] = "18a8c7dd1c9e936dbb47118f34d55a616fe1c165"
# D1: judge surface. The constant is read from the BASE version of this module, because the
# judge always runs from the base worktree; editing it in S buys nothing.
#
# Residual limitation (human review, not code): a COMMON test module of S can still tamper
# with pytest at import time (for example, monkeypatching pytest internals from
# tests/test_x.py). Only the configured surface below is enforced mechanically.
_PC_JUDGE_SURFACE: Final[tuple[str, ...]] = (
    "c5t/intent.py",
    "c5t/intent_*.py",  # F0 4A: intent.py's code now lives in these modules
    "c5t/judge_*.py",
    "c5t/pytest_probe.py",
    "c5t/gate.py",
    "c5t/verifier.py",
    "c5t/verifiers/**",
    # the code that makes, guards, stores and checks attestations
    "c5t/attest.py",
    "c5t/merge.py",
    "c5t/paths.py",
    "c5t/db.py",
    # the commands, policy and receipt format that reach the judge, and the gate's thresholds
    "c5t/cli.py",
    "c5t/intent_cli.py",
    "c5t/policy.py",
    "c5t/receipt_schema.py",
    "c5t/packs_env.py",
    "harness_gates.yaml",  # paths are matched case-folded
    # the hook and the files that wire it in (the agent CLI's tool hook, pre-commit)
    "tools/c5t_hook.py",
    ".pre-commit-config.yaml",
    ".claude/settings.json",
    ".c5t/waivers/**",
    "conftest.py",
    "**/conftest.py",
    # pytest config files, at the root and in any rootdir/inifile pytest might pick up
    "pytest.toml",
    ".pytest.toml",
    "pytest.ini",
    ".pytest.ini",
    "pyproject.toml",
    "tox.ini",
    "setup.cfg",
    "**/pytest.toml",
    "**/.pytest.toml",
    "**/pytest.ini",
    "**/.pytest.ini",
    "**/pyproject.toml",
    "**/tox.ini",
    "**/setup.cfg",
)
# Older signed trees use c5t/. Keep those patterns and protect their new locations.
JUDGE_SURFACE: Final[tuple[str, ...]] = (
    *_PC_JUDGE_SURFACE,
    *(
        "src/c5t/verification/loop/" + pattern.removeprefix("c5t/")
        for pattern in _PC_JUDGE_SURFACE
        if pattern.startswith("c5t/")
    ),
    "src/c5t/core/git.py",
    "src/c5t/core/process.py",
    "src/c5t/core/db.py",
    "src/c5t/core/paths.py",
    "src/c5t/core/policy.py",
    "src/c5t/core/receipt_schema.py",
    "src/c5t/decisions/records/**",
    "migrations/**",
    "src/c5t/verification/checkrun/**",
    "src/c5t/verification/gate/**",
    "src/c5t/verification/packs/**",
    "src/c5t/execution/hook/**",
    "src/c5t/execution/harness/protected.py",
    "src/c5t/verification/loop/external_judge.py",
    "src/c5t/verification/loop/antigaming.py",
    "src/c5t/__init__.py",
    "src/c5t/core/__init__.py",
    "src/c5t/verification/__init__.py",
    "src/c5t/verification/loop/__init__.py",
)
INDETERMINATE: Final[str] = "indeterminate"
ANTIGAMING_HELD: Final[str] = "anti-gaming findings held for the owner's signature"
READ_ONLY_TOOLS_BY_HOST: Final[dict[str, frozenset[str]]] = {
    "claude": frozenset(
        {
            "Read",
            "Glob",
            "Grep",
            "LS",
            "WebFetch",
            "WebSearch",
            "TodoRead",
            "ListMcpResourcesTool",
            "ReadMcpResourceTool",
        }
    ),
    "opencode": frozenset(
        {"read", "glob", "grep", "list", "ls", "webfetch", "websearch", "todoread"}
    ),
    "hermes": frozenset({"read_file", "search_files", "list_files", "find_files"}),
}
EDIT_TOOLS_BY_HOST: Final[dict[str, frozenset[str]]] = {
    "claude": frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"}),
    "opencode": frozenset({"edit", "write", "patch", "apply_patch"}),
    "hermes": frozenset({"write_file", "edit_file", "patch", "apply_patch"}),
}
SHELL_TOOLS_BY_HOST: Final[dict[str, frozenset[str]]] = {
    "claude": frozenset({"Bash"}),
    "opencode": frozenset({"bash", "shell"}),
    "hermes": frozenset({"terminal", "bash", "execute_command"}),
}
READ_TOOLS: Final[frozenset[str]] = frozenset[str]().union(*READ_ONLY_TOOLS_BY_HOST.values())
EDIT_TOOLS: Final[frozenset[str]] = frozenset[str]().union(*EDIT_TOOLS_BY_HOST.values())
SHELL_TOOLS: Final[frozenset[str]] = frozenset[str]().union(*SHELL_TOOLS_BY_HOST.values())
HOOK_HOSTS: Final[frozenset[str]] = frozenset(EDIT_TOOLS_BY_HOST)
_RESERVED_NAMES: Final[frozenset[str]] = frozenset(
    {"pytestmark", "pytest_plugins", "collect_ignore", "collect_ignore_glob", "__all__"}
)
_BUILTIN_NAMES: Final[frozenset[str]] = frozenset(dir(builtins))
_REQUIRES_HYPOTHESIS: Final[frozenset[str]] = frozenset({"fix", "physics", "perf"})
_REQUIRES_TESTS: Final[frozenset[str]] = frozenset({"fix", "feature", "refactor"})
_JUDGE_KINDS: Final[frozenset[str]] = frozenset({"fix", "physics", "perf"})
_METRIC_KINDS: Final[frozenset[str]] = frozenset({"physics", "perf"})
_RUNNER = Callable[[str, Path], subprocess.CompletedProcess[str]]
TEST_TIMEOUT_S: Final[int] = 1800


class IntentError(Exception):
    """Base class for ChangeIntent violations."""


class ConfigError(IntentError):
    """The repository configuration does not allow a proof to run."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail or reason
        super().__init__(self.detail)


class GitError(IntentError):
    """A git ref or command failed during verification."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail or reason
        super().__init__(self.detail)


class IntentNotFound(IntentError):
    """No matching intent exists."""


class IntentValidationError(IntentError):
    """The intent is incomplete or malformed."""


class IntentConflict(IntentError):
    """Another intent is already open."""


class IntentScopeError(IntentError):
    """A path is outside the repository or outside the intent scope."""


class IntentVerificationError(IntentError):
    """The intent cannot be verified or the verification failed."""


class BaseProbeMissing(IntentVerificationError):
    """The base commit has no c5t/pytest_probe.py: D1 INDETERMINATE, never S's probe."""

    REASON: ClassVar[str] = "base_probe_missing"

    def __init__(self, detail: str) -> None:
        self.detail = detail or self.REASON
        super().__init__(self.detail)


class IntentStatusError(IntentValidationError):
    """The intent status does not allow this action."""


class InvalidExternalRef(IntentValidationError):
    """An external reference is not a Linear key or a safe Linear URL."""


@dataclass(frozen=True)
class IntentSpec:
    """Input for a new intent; CLI and tests build this."""

    kind: str
    title: str
    scope: tuple[str, ...]
    hypothesis: str = ""
    evidence: str = ""
    tests: tuple[str, ...] = ()
    risk: str = "low"
    metric_name: str = ""
    metric_unit: str = ""
    baseline: str = ""
    target: str = ""
    comparator: str = ""
    method: str = ""


@dataclass(frozen=True)
class Intent:
    intent_id: str
    created_at: str
    kind: str
    title: str
    hypothesis: str
    evidence: str
    metric_name: str
    metric_unit: str
    baseline: str
    target: str
    comparator: str
    method: str
    scope: tuple[str, ...]
    tests: tuple[str, ...]
    risk: str
    status: str
    verified_at: str | None
    detail: str
    base_sha: str = ""
    scope_sha: str = ""
    branch: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class CheckResult:
    allowed: bool
    reason: str
    intent_id: str | None
    path: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class VerifyResult:
    intent_id: str
    status: str
    detail: str
    base_returncode: int | None = None
    current_returncode: int | None = None
    base_sha: str = ""
    scope_sha: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class MergeCheckResult:
    allowed: bool
    reason: str
    violations: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class IntentNote:
    event_id: int
    intent_id: str
    ts: str
    text: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class IntentEventRecord:
    event_id: int
    intent_id: str
    ts: str
    action: str
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {
            "event_id": self.event_id,
            "ts": self.ts,
            "action": self.action,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class IntentPage:
    intents: tuple[dict[str, object], ...]
    total: int

    def to_dict(self) -> dict[str, object]:
        return {"intents": list(self.intents), "total": self.total}


@dataclass(frozen=True)
class ExternalRefSetResult:
    intent_id: str
    event_id: int
    ts: str
    provider: str
    external_id: str
    url: str | None
    source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "intent_id": self.intent_id,
            "event_id": self.event_id,
            "ts": self.ts,
            "provider": self.provider,
            "external_id": self.external_id,
            "url": self.url,
            "source": self.source,
            "valid": True,
        }


@dataclass(frozen=True)
class Proof:
    base_sha: str = ""
    scope_sha: str = ""


@dataclass(frozen=True)
class PackagePlan:
    current: tuple[str, ...]
    base: tuple[str, ...]
    bootstrap: bool
    reason: str = ""
    detail: str = ""


@dataclass(frozen=True)
class VerifyOutcome:
    status: str
    detail: str
    reason: str = ""
    base_rc: int | None = None
    current_rc: int | None = None
    proof: Proof | None = None
    packages_base: tuple[str, ...] = ()
    packages_current: tuple[str, ...] = ()
    origins: dict[str, object] | None = None
    origin_mode: str = ""
    side: str = ""
    kind: str = ""
    command_index: int | None = None
    module: str = ""
    record: object | None = None
    origins_null: bool = False
    missing_side: str | None = None
    imports_base: dict[str, list[str]] | None = None
    imports_current: dict[str, list[str]] | None = None
    event: dict[str, object] | None = None
    failed_scope_sha: str = ""
    judge_surface_changed: bool = False
    surface_paths: tuple[str, ...] = ()
    surface_skipped: tuple[str, ...] = ()


@dataclass
class _FixContext:
    intent: Intent
    repo: Path
    base: str
    runner: _RUNNER
    plan: PackagePlan
    base_sha: str
    scope_hash: str
    probe_source: Path | None = None
    current_root: Path | None = None
    judge_mode: bool = False
    judge_meta: dict[str, object] = field(default_factory=dict[str, object])
    base_results: list[tuple[int, dict[str, object] | None]] = field(
        default_factory=list[tuple[int, dict[str, object] | None]]
    )
    current_results: list[tuple[int, dict[str, object] | None]] = field(
        default_factory=list[tuple[int, dict[str, object] | None]]
    )
    base_failed: list[str] = field(default_factory=list[str])
    base_rc: int | None = None
    current_rc: int | None = None
    base_problem: str = ""
    current_problem: str = ""
    base_payload_reason: str = ""
    current_payload_reason: str = ""
    base_payload_index: int = -1
    current_payload_index: int = -1
    base_module_reason: str = ""
    current_module_reason: str = ""
    base_module: str = ""
    current_module: str = ""
    base_record: object | None = None
    current_record: object | None = None
    base_module_index: int = -1
    current_module_index: int = -1
    base_imports: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    current_imports: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    surface_paths: tuple[str, ...] = ()
    surface_skipped: tuple[str, ...] = ()
    waiver: dict[str, object] | None = None
    attestation: dict[str, object] | None = None
