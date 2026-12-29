"""Engineering gate runner for c5t-harness.

The gate is intentionally boring: it runs the tools that already exist, parses
their output, and blocks on the configured thresholds. A missing required tool
is an error, never a silent skip.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shlex
import shutil
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict, cast

import yaml

from . import paths
from .judge_gate_process import _CONTAINMENT_ENV as _CONTAINMENT_ENV
from .judge_gate_process import COMMAND_TIMEOUT_S as COMMAND_TIMEOUT_S
from .judge_gate_process import GateError as GateError
from .judge_gate_process import _attach_windows_job as _attach_windows_job
from .judge_gate_process import _format_timeout_detail as _format_timeout_detail
from .judge_gate_process import _JobBasicAccountingInfo as _JobBasicAccountingInfo
from .judge_gate_process import _JobBasicLimitInfo as _JobBasicLimitInfo
from .judge_gate_process import _JobExtendedLimitInfo as _JobExtendedLimitInfo
from .judge_gate_process import _JobIoCounters as _JobIoCounters
from .judge_gate_process import _join_outputs as _join_outputs
from .judge_gate_process import _kill_posix_tree as _kill_posix_tree
from .judge_gate_process import _kill_process_tree as _kill_process_tree
from .judge_gate_process import _kill_windows_fallback as _kill_windows_fallback
from .judge_gate_process import _popen_kwargs as _popen_kwargs
from .judge_gate_process import _read_output as _read_output
from .judge_gate_process import _reap_process as _reap_process
from .judge_gate_process import _require_posix_containment as _require_posix_containment
from .judge_gate_process import _safe_kill as _safe_kill
from .judge_gate_process import _WindowsJob as _WindowsJob
from .judge_gate_process import run_command as run_command

DEFAULT_CONFIG = paths.repo_root() / "HARNESS_GATES.yaml"
SUITE_TIMEOUT_S = 3600  # the whole test suite takes about 25 min on a busy PC
COVERAGE_WORKERS = 6


@dataclass(frozen=True)
class Threshold:
    warn: float | None = None
    block: float | None = None


@dataclass(frozen=True)
class Profile:
    name: str
    root: str
    mode: str
    tests: bool
    coverage_branch: str
    thresholds: dict[str, Threshold]
    required_tools: tuple[str, ...]
    optional_tools: tuple[str, ...]
    advisory: frozenset[str]
    size_paths: tuple[str, ...] = ()
    size_baseline: str | None = None


@dataclass(frozen=True)
class FunctionMetric:
    file: str
    name: str
    start: int
    end: int
    nloc: int
    ccn: int
    params: int


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    value: str | float | None = None
    limit: str | None = None
    details: str = ""


@dataclass(frozen=True)
class GateReport:
    profile: str
    generated_at: str
    checks: tuple[Check, ...]
    blocked: bool
    partial: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "generated_at": self.generated_at,
            "blocked": self.blocked,
            "partial": self.partial,
            "checks": [asdict(check) for check in self.checks],
        }

    def to_markdown(self) -> str:
        status = "BLOCKED" if self.blocked else "PARTIAL" if self.partial else "PASS"
        lines = [
            f"# C5T gate — {self.profile}",
            "",
            f"Generated: {self.generated_at}",
            f"Status: **{status}**",
            "",
            "## Code health",
            "",
            "| Check | Status | Value | Limit | Details |",
            "|---|---|---|---|---|",
        ]
        for check in self.checks:
            details = check.details.replace("|", "\\|")[:160]
            lines.append(
                f"| {check.name} | {check.status} | {check.value or ''} | "
                f"{check.limit or ''} | {details} |"
            )
        lines.extend(
            [
                "",
                "## Physical validity",
                "",
                "Physics gates are defined by the verification packs.",
                "",
            ]
        )
        return "\n".join(lines)


class RawThreshold(TypedDict, total=False):
    warn: float | int | None
    block: float | int | None


class RawTools(TypedDict, total=False):
    required: list[str]
    optional: list[str]


class RawProfile(TypedDict, total=False):
    root: str
    mode: str
    tests: bool
    coverage_branch: str
    thresholds: dict[str, RawThreshold]
    tools: RawTools
    advisory: list[str]
    size_paths: list[str]
    size_baseline: str


class RawConfig(TypedDict):
    version: int
    profiles: dict[str, RawProfile]


def _parse_thresholds(data: RawProfile) -> dict[str, Threshold]:
    thresholds: dict[str, Threshold] = {}
    for key, value in (data.get("thresholds") or {}).items():
        thresholds[key] = Threshold(
            warn=_optional_float(value.get("warn")),
            block=_optional_float(value.get("block")),
        )
    return thresholds


def _parse_tools(data: RawProfile) -> tuple[tuple[str, ...], tuple[str, ...]]:
    tools = data.get("tools") or {}
    required = tuple(str(item) for item in tools.get("required") or ())
    optional = tuple(str(item) for item in tools.get("optional") or ())
    return required, optional


def _read_profile(name: str, config_path: Path | None) -> RawProfile:
    path = config_path or DEFAULT_CONFIG
    if not path.exists():
        raise GateError(f"gate config not found: {path}")
    raw_obj: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw_obj, dict):
        raise GateError("gate config must be a mapping")
    raw = cast(RawConfig, raw_obj)
    if raw.get("version") != 1:
        raise GateError("gate config must be a version 1 mapping")
    profiles = raw.get("profiles")
    if not profiles or name not in profiles:
        raise GateError(f"profile not found: {name}")
    data = profiles[name]
    return data


def load_profile(
    name: str = "c5t-core",
    config_path: Path | None = None,
) -> Profile:
    data = _read_profile(name, config_path)
    required, optional = _parse_tools(data)
    return Profile(
        name=name,
        root=str(data.get("root") or "c5t"),
        mode=str(data.get("mode") or "absolute"),
        tests=bool(data.get("tests", True)),
        coverage_branch=str(data.get("coverage_branch") or "main"),
        thresholds=_parse_thresholds(data),
        required_tools=required,
        optional_tools=optional,
        advisory=frozenset(str(item) for item in data.get("advisory") or ()),
        size_paths=tuple(str(item) for item in data.get("size_paths") or ()),
        size_baseline=data.get("size_baseline"),
    )


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def resolve_tool(name: str) -> str | None:
    override = os.environ.get(f"C5T_{name.upper().replace('-', '_')}")
    if override and Path(override).exists():
        return override
    # No resolve(): a POSIX venv python is a symlink, and following it leaves the venv's bin.
    return shutil.which(name) or shutil.which(name, path=str(Path(sys.executable).parent))


def _short(text: str, limit: int = 12) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " / ".join(lines[:limit])


def _missing_tools(profile: Profile) -> tuple[str, ...]:
    return tuple(tool for tool in profile.required_tools if resolve_tool(tool) is None)


def command_check(
    name: str,
    argv: list[str],
    cwd: Path,
    *,
    advisory: bool = False,
) -> Check:
    executable = resolve_tool(argv[0])
    if executable is None:
        return Check(name, "error", details=f"missing tool: {argv[0]}")
    return_code, output = run_command([executable, *argv[1:]], cwd)
    if return_code == 0:
        return Check(name, "pass", value="exit 0")
    status = "warn" if advisory else "fail"
    return Check(name, status, value=f"exit {return_code}", details=_short(output))


def parse_lizard_csv(output: str) -> tuple[FunctionMetric, ...]:
    metrics: list[FunctionMetric] = []
    for row in csv.reader(io.StringIO(output)):
        if len(row) < 11:
            continue
        try:
            nloc, ccn, params = int(row[0]), int(row[1]), int(row[3])
            start, end = int(row[9]), int(row[10])
        except ValueError:
            continue
        metrics.append(
            FunctionMetric(
                file=row[6].replace("\\", "/"),
                name=row[7],
                start=start,
                end=end,
                nloc=nloc,
                ccn=ccn,
                params=params,
            )
        )
    return tuple(metrics)


def fixed_commands(profile: Profile) -> tuple[tuple[str, list[str]], ...]:
    return (
        ("lint", ["ruff", "check", "."]),
        ("format", ["ruff", "format", "--check", "."]),
        ("types", ["pyright", profile.root]),
        ("cc", ["ruff", "check", "--select", "C901", "."]),
        ("params", ["ruff", "check", "--select", "PLR0913", "."]),
        ("blind_except", ["ruff", "check", "--select", "BLE001,S110,S112", "."]),
        ("nesting", ["ruff", "check", "--select", "PLR1702", "--preview", "."]),
        ("secrets", ["gitleaks", "detect", "--no-banner", "--redact", "--source", "."]),
        ("cycles", ["lint-imports"]),
    )


def lizard_command(profile: Profile, executable: str = "lizard") -> list[str]:
    return [executable, "--csv", profile.root]


def complexipy_command(
    profile: Profile, work_dir: Path, executable: str = "complexipy"
) -> list[str]:
    return [
        executable,
        profile.root,
        "--output-format",
        "json",
        "--output",
        str(work_dir / "complexipy.json"),
    ]


def diff_cover_command(
    profile: Profile, coverage_xml: Path, executable: str = "diff-cover"
) -> list[str]:
    threshold = profile.thresholds.get("diff_coverage")
    fail_under = threshold.block if threshold is not None else 0
    return [
        executable,
        str(coverage_xml),
        f"--compare-branch={profile.coverage_branch}",
        f"--fail-under={fail_under}",
    ]


def optional_commands(profile: Profile) -> tuple[tuple[str, list[str]], ...]:
    return (
        ("dead_code", ["vulture", profile.root, "--min-confidence", "80"]),
        (
            "duplication",
            [
                "pylint",
                "--disable=all",
                "--enable=duplicate-code",
                "--min-similarity-lines=30",
                profile.root,
            ],
        ),
    )


def hook_commands(profile: Profile, work_dir: Path) -> tuple[str, ...]:
    commands = [argv for _, argv in fixed_commands(profile)]
    commands.extend(
        [
            lizard_command(profile),
            complexipy_command(profile, work_dir),
            coverage_command(profile, work_dir),
            diff_cover_command(profile, work_dir / "coverage.xml"),
        ]
    )
    commands.extend(argv for _, argv in optional_commands(profile))
    return tuple(
        shlex.join(
            "python" if part == sys.executable else part.replace(chr(92), "/") for part in argv
        )
        for argv in commands
    )


def lizard_metrics(profile: Profile, repo: Path) -> tuple[Check, tuple[FunctionMetric, ...]]:
    executable = resolve_tool("lizard")
    if executable is None:
        return Check("lizard", "error", details="missing tool: lizard"), ()
    return_code, output = run_command(lizard_command(profile, executable), repo)
    if return_code != 0:
        return Check("lizard", "fail", value=f"exit {return_code}", details=_short(output)), ()
    functions = parse_lizard_csv(output)
    return Check("lizard", "pass", value=f"{len(functions)} functions"), functions


def metric_check(
    name: str,
    functions: tuple[FunctionMetric, ...],
    attr: str,
    threshold: Threshold | None,
) -> Check:
    if threshold is None:
        return Check(name, "skip", details="threshold not configured")
    if not functions:
        return Check(name, "skip", details="no functions measured")
    value, worst = max(
        ((getattr(item, attr), item) for item in functions), key=lambda pair: pair[0]
    )
    status = threshold_status(float(value), threshold)
    limit = f"warn {threshold.warn} / block {threshold.block}"
    details = f"{worst.file}:{worst.start} {worst.name}={value}"
    return Check(name, status, value=float(value), limit=limit, details=details)


def threshold_status(value: float, threshold: Threshold) -> str:
    if threshold.block is not None and value > threshold.block:
        return "fail"
    if threshold.warn is not None and value > threshold.warn:
        return "warn"
    return "pass"


def read_size_baseline(path: Path) -> dict[str, int]:
    """`<path> <lines>` per line, `#` comments. A missing file is an empty (stricter) baseline."""
    if not path.exists():
        return {}
    baseline: dict[str, int] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            name, count = line.rsplit(None, 1)
            baseline[name] = int(count)
    return baseline


def file_lines_command(profile: Profile, executable: str = "pylint") -> list[str]:
    threshold = profile.thresholds["file_lines"]
    reported = threshold.warn if threshold.warn is not None else threshold.block
    return [
        executable,
        # No repo config: a planted .pylintrc could ignore files or raise the limit.
        f"--rcfile={os.devnull}",
        "--disable=all",
        # The two info messages expose inline disable and skip-file pragmas.
        "--enable=too-many-lines,suppressed-message,file-ignored",
        f"--max-module-lines={reported:g}",
        "--output-format=json",
        *profile.size_paths,
    ]


def parse_module_lines(output: str) -> tuple[dict[str, int], list[str]]:
    """pylint JSON -> (lines per file over the limit, files pylint could not measure)."""
    counts: dict[str, int] = {}
    unmeasured: list[str] = []
    for item in json.JSONDecoder().raw_decode(output)[0]:
        name = str(item["path"]).replace("\\", "/")
        if item["symbol"] == "too-many-lines":
            # "Too many lines in module (801/500)"
            counts[name] = int(str(item["message"]).rsplit("(", 1)[1].split("/")[0])
        else:
            unmeasured.append(f"{name}: {item['message']}")
    return counts, unmeasured


def classify_file_lines(
    counts: dict[str, int], baseline: dict[str, int], block: float
) -> tuple[list[str], list[str]]:
    """Over block fails unless the baseline holds the file at or under its recorded length."""
    blocked: list[str] = []
    warned: list[str] = []
    for name, lines in sorted(counts.items()):
        recorded = baseline.get(name)
        if lines <= block:
            warned.append(f"{name}={lines}")
        elif recorded is not None and lines <= recorded:
            warned.append(f"{name}={lines} (baseline {recorded})")
        elif recorded is not None:
            blocked.append(f"{name}={lines} (grew past baseline {recorded})")
        else:
            blocked.append(f"{name}={lines}")
    return blocked, warned


def file_size_check(profile: Profile, repo: Path) -> Check:
    """Lines per .py file, counted by pylint too-many-lines. Fail-closed: no pylint => error."""
    threshold = profile.thresholds.get("file_lines")
    if threshold is None or threshold.block is None or not profile.size_paths:
        return Check("file_lines", "skip", details="threshold not configured")
    executable = resolve_tool("pylint")
    if executable is None:
        return Check("file_lines", "error", details="missing tool: pylint")
    return_code, output = run_command(file_lines_command(profile, executable), repo)
    if return_code & 32:  # usage error (127 = timeout or launch failure also sets it)
        return Check("file_lines", "error", value=f"exit {return_code}", details=_short(output))
    try:
        baseline = read_size_baseline(repo / profile.size_baseline) if profile.size_baseline else {}
        counts, unmeasured = parse_module_lines(output)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        return Check("file_lines", "error", value=f"exit {return_code}", details=f"{exc!r}")
    blocked, warned = classify_file_lines(counts, baseline, threshold.block)
    blocked = unmeasured + blocked
    status = "fail" if blocked else "warn" if warned else "pass"
    value = f"{len(blocked)} blocked / {len(warned)} warn"
    limit = f"warn {threshold.warn} / block {threshold.block}"
    return Check(
        "file_lines", status, value=value, limit=limit, details="; ".join(blocked + warned)
    )


def _worst_complexity(profile: Profile, rows: list[dict[str, Any]]) -> Check:
    worst = max(rows, key=lambda item: int(item.get("complexity", 0)))
    value = int(worst.get("complexity", 0))
    threshold = profile.thresholds.get("cognitive")
    status = threshold_status(float(value), threshold) if threshold else "skip"
    details = (
        f"{worst.get('file_name')}:{worst.get('line_start')} {worst.get('function_name')}={value}"
    )
    limit = f"warn {threshold.warn} / block {threshold.block}" if threshold else None
    return Check("cognitive", status, value=value, limit=limit, details=details)


def complexipy_metrics(profile: Profile, repo: Path, work_dir: Path) -> Check:
    executable = resolve_tool("complexipy")
    if executable is None:
        return Check("cognitive", "error", details="missing tool: complexipy")
    output_path = work_dir / "complexipy.json"
    return_code, output = run_command(
        complexipy_command(profile, work_dir, executable),
        repo,
    )
    if return_code != 0 or not output_path.exists():
        return Check("cognitive", "fail", value=f"exit {return_code}", details=_short(output))
    try:
        rows_obj = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return Check("cognitive", "error", details=f"invalid complexipy output: {exc}")
    if not isinstance(rows_obj, list) or not rows_obj:
        return Check("cognitive", "skip", details="no functions measured")
    rows_raw = cast(list[object], rows_obj)
    rows = [cast(dict[str, Any], item) for item in rows_raw if isinstance(item, dict)]
    if not rows:
        return Check("cognitive", "skip", details="no functions measured")
    return _worst_complexity(profile, rows)


def coverage_status(value: float, threshold: Threshold) -> str:
    if threshold.block is not None and value < threshold.block:
        return "fail"
    if threshold.warn is not None and value < threshold.warn:
        return "warn"
    return "pass"


def coverage_command(profile: Profile, work_dir: Path) -> list[str]:
    command = [sys.executable, "-m", "pytest", "-q"]
    if not os.environ.get("PYTEST_XDIST_WORKER"):
        command.extend(["-n", str(COVERAGE_WORKERS), "--dist", "loadgroup"])
    command.extend(
        [
            f"--cov={profile.root}",
            f"--cov-report=json:{work_dir / 'coverage.json'}",
            f"--cov-report=xml:{work_dir / 'coverage.xml'}",
        ]
    )
    return command


def coverage_run(
    profile: Profile,
    repo: Path,
    work_dir: Path,
    run_tests: bool,
) -> tuple[Check, dict[str, Any] | None, Path | None]:
    if not run_tests:
        return Check("total_coverage", "skip", details="--no-tests"), None, None
    coverage_file = work_dir / ".coverage"
    env = {"COVERAGE_FILE": str(coverage_file)}
    return_code, output = run_command(
        coverage_command(profile, work_dir), repo, env=env, timeout_s=SUITE_TIMEOUT_S
    )
    if return_code != 0:
        return (
            Check("test_run", "fail", value=f"exit {return_code}", details=_short(output)),
            None,
            None,
        )
    json_path = work_dir / "coverage.json"
    xml_path = work_dir / "coverage.xml"
    try:
        data_obj = json.loads(json_path.read_text(encoding="utf-8"))
        if not isinstance(data_obj, dict):
            raise TypeError("coverage json is not a mapping")
        data = cast(dict[str, Any], data_obj)
        totals = data.get("totals")
        if not isinstance(totals, dict):
            raise TypeError("coverage totals missing")
        total = float(cast(dict[str, Any], totals)["percent_covered"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return (
            Check("test_run", "error", details=f"invalid coverage json: {exc}"),
            None,
            xml_path,
        )
    threshold = profile.thresholds.get("total_coverage")
    status = coverage_status(total, threshold) if threshold else "skip"
    limit = f"warn {threshold.warn} / block {threshold.block}" if threshold else None
    return Check("total_coverage", status, value=f"{total:.1f}%", limit=limit), data, xml_path


def _coverage_entry(data: dict[str, Any], file: str) -> dict[str, Any] | None:
    files = data.get("files")
    if not isinstance(files, dict):
        return None
    entry = cast(dict[str, Any], files).get(file)
    if not isinstance(entry, dict):
        entry = cast(dict[str, Any], files).get(file.replace("/", "\\"))
    if not isinstance(entry, dict):
        return None
    entry_data = cast(dict[str, Any], entry)
    return entry_data


def coverage_fraction(data: dict[str, Any], file: str, start: int, end: int) -> float:
    entry_data = _coverage_entry(data, file)
    if entry_data is None:
        return 0.0
    executed = set(cast(list[int], entry_data.get("executed_lines") or []))
    missing = set(cast(list[int], entry_data.get("missing_lines") or []))
    lines = [line for line in range(start, end + 1) if line in executed or line in missing]
    if not lines:
        return 1.0
    return sum(1 for line in lines if line in executed) / len(lines)


def crap_value(ccn: int, coverage: float) -> float:
    return ccn**2 * (1.0 - coverage) ** 3 + ccn


def crap_check(
    profile: Profile,
    functions: tuple[FunctionMetric, ...],
    coverage_data: dict[str, Any] | None,
) -> Check:
    threshold = profile.thresholds.get("crap")
    if coverage_data is None:
        return Check("crap", "skip", details="coverage not measured")
    if threshold is None:
        return Check("crap", "skip", details="threshold not configured")
    if not functions:
        return Check("crap", "skip", details="no functions measured")
    scored = [
        (
            crap_value(item.ccn, coverage_fraction(coverage_data, item.file, item.start, item.end)),
            item,
        )
        for item in functions
    ]
    value, worst = max(scored, key=lambda pair: pair[0])
    status = threshold_status(value, threshold)
    details = f"{worst.file}:{worst.start} {worst.name}={value:.1f}"
    limit = f"warn {threshold.warn} / block {threshold.block}"
    return Check("crap", status, value=round(value, 1), limit=limit, details=details)


def diff_coverage_check(
    profile: Profile,
    repo: Path,
    work_dir: Path,
    coverage_xml: Path | None,
) -> Check:
    if coverage_xml is None:
        return Check("diff_coverage", "skip", details="coverage not measured")
    executable = resolve_tool("diff-cover")
    if executable is None:
        return Check("diff_coverage", "error", details="missing tool: diff-cover")
    threshold = profile.thresholds.get("diff_coverage")
    if threshold is None or threshold.block is None:
        return Check("diff_coverage", "skip", details="threshold not configured")
    return_code, output = run_command(
        diff_cover_command(profile, coverage_xml, executable),
        repo,
    )
    if return_code == 0:
        return Check("diff_coverage", "pass", value=f">= {threshold.block}%")
    if "no lines" in output.lower() or "no diff" in output.lower():
        return Check("diff_coverage", "skip", details="no changed lines")
    limit = f">= {threshold.block}%"
    return Check(
        "diff_coverage", "fail", value="below threshold", limit=limit, details=_short(output)
    )


def optional_checks(profile: Profile, repo: Path) -> list[Check]:
    checks: list[Check] = []
    for tool, argv in optional_commands(profile):
        if tool not in profile.optional_tools:
            continue
        check = command_check(tool, argv, repo, advisory=True)
        checks.append(check)
    return checks


def _fixed_checks(profile: Profile, root: Path) -> list[Check]:
    checks: list[Check] = []
    for name, argv in fixed_commands(profile):
        checks.append(command_check(name, argv, root))
    return checks


def _blocking_failure(checks: list[Check], profile: Profile) -> bool:
    blocked = any(
        check.status in {"fail", "error"} and check.name not in profile.advisory for check in checks
    )
    return blocked


def run_gate(
    profile_name: str = "c5t-core",
    repo: Path | None = None,
    config_path: Path | None = None,
    run_tests: bool = True,
    json_path: Path | None = None,
    md_path: Path | None = None,
) -> GateReport:
    root = (repo or paths.repo_root()).resolve()
    profile = load_profile(profile_name, config_path)
    generated_at = datetime.now(UTC).isoformat(timespec="seconds")
    checks: list[Check] = []
    missing = _missing_tools(profile)
    if missing:
        checks.append(Check("toolchain", "error", details="missing: " + ", ".join(missing)))
        report = GateReport(profile.name, generated_at, tuple(checks), True, not run_tests)
        write_report(report, json_path, md_path)
        return report

    checks.extend(_fixed_checks(profile, root))
    lizard_check, functions = lizard_metrics(profile, root)
    checks.append(lizard_check)
    checks.append(
        metric_check("cyclomatic", functions, "ccn", profile.thresholds.get("cyclomatic"))
    )
    checks.append(metric_check("params", functions, "params", profile.thresholds.get("params")))
    checks.append(
        metric_check("function_nloc", functions, "nloc", profile.thresholds.get("function_nloc"))
    )
    checks.append(file_size_check(profile, root))

    with tempfile.TemporaryDirectory(prefix="c5t-gate-") as tmp:
        work_dir = Path(tmp)
        checks.append(complexipy_metrics(profile, root, work_dir))
        coverage_check, coverage_data, coverage_xml = coverage_run(
            profile,
            root,
            work_dir,
            run_tests,
        )
        checks.append(coverage_check)
        checks.append(crap_check(profile, functions, coverage_data))
        checks.append(diff_coverage_check(profile, root, work_dir, coverage_xml))

    checks.extend(optional_checks(profile, root))
    blocked = _blocking_failure(checks, profile)
    report = GateReport(profile.name, generated_at, tuple(checks), blocked, not run_tests)
    write_report(report, json_path, md_path)
    return report


def write_report(report: GateReport, json_path: Path | None, md_path: Path | None) -> None:
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    if md_path:
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(report.to_markdown(), encoding="utf-8")
