"""Command line entry point for c5t-harness."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from c5t.core.process import run_tool

from . import __version__, attest, db, db_cli, doctor, external_judge, intent_cli, paths
from . import intent as intent_module
from . import merge as merge_module

if TYPE_CHECKING:
    from . import gate

# Extra subcommand modules; each exposes register(sub) and sets its handler via
# set_defaults(func=...). Add a module here instead of editing build_parser.
COMMAND_MODULES: tuple[str, ...] = (
    "c5t.verification.loop.annex",
    "c5t.decisions.records.decisions_cli",
    "c5t.decisions.records.rpc",
    "c5t.verification.loop.selftest",
)


def _register_command_modules(sub: Any) -> None:
    for name in COMMAND_MODULES:
        importlib.import_module(name).register(sub)  # import errors propagate: fail closed


def _add_new_intent(intent_sub: argparse._SubParsersAction) -> None:
    intent_new = intent_sub.add_parser("new", allow_abbrev=False, help="create a ChangeIntent")
    intent_new.add_argument("--kind", required=True, choices=sorted(intent_module.KINDS))
    intent_new.add_argument("--title", required=True)
    intent_new.add_argument("--scope", action="append", required=True, help="repo-relative path")
    intent_new.add_argument("--test", action="append", help="test command; repeatable")
    intent_new.add_argument("--hypothesis", help="root-cause hypothesis")
    intent_new.add_argument("--evidence", help="file:line evidence")
    intent_new.add_argument("--risk", default="low", choices=sorted(intent_module.RISKS))
    intent_new.add_argument("--metric-name")
    intent_new.add_argument("--metric-unit")
    intent_new.add_argument("--baseline")
    intent_new.add_argument("--target")
    intent_new.add_argument("--comparator")
    intent_new.add_argument("--method")
    intent_new.add_argument("--replace", action="store_true", help="supersede the open intent")
    intent_new.add_argument("--replace-reason", help="reason required with --replace")
    intent_new.add_argument("--repo", type=Path, help="repository root (default: c5t-core)")
    intent_new.add_argument("--json", action="store_true")


def _add_intent_checks(intent_sub: argparse._SubParsersAction) -> None:
    intent_check = intent_sub.add_parser(
        "check", allow_abbrev=False, help="check a path or the staged set"
    )
    intent_check.add_argument("--path", action="append", help="path to check; repeatable")
    intent_check.add_argument("--staged", action="store_true", help="check git staged paths")
    intent_check.add_argument("--repo", type=Path)
    intent_check.add_argument("--json", action="store_true")

    intent_verify = intent_sub.add_parser(
        "verify", allow_abbrev=False, help="run the declared verification"
    )
    intent_verify.add_argument("--id", required=True)
    intent_verify.add_argument("--base", default="HEAD", help="base ref for red->green")
    intent_verify.add_argument("--repo", type=Path)
    intent_verify.add_argument("--json", action="store_true")

    intent_show = intent_sub.add_parser("show", allow_abbrev=False, help="show one intent")
    intent_show.add_argument("--id", required=True)
    intent_show.add_argument("--json", action="store_true")
    intent_reopen = intent_sub.add_parser(
        "reopen", allow_abbrev=False, help="reopen a verified or failed intent"
    )
    intent_reopen.add_argument("--id", required=True)
    intent_reopen.add_argument("--reason", required=True)
    intent_reopen.add_argument("--repo", type=Path)
    intent_reopen.add_argument("--json", action="store_true")


def _add_intent_history(intent_sub: argparse._SubParsersAction) -> None:
    intent_note = intent_sub.add_parser(
        "note", allow_abbrev=False, help="append a note to an intent"
    )
    intent_note.add_argument("--id", required=True)
    intent_note.add_argument("--text", required=True)
    intent_note.add_argument("--json", action="store_true")

    intent_cancel = intent_sub.add_parser(
        "cancel", allow_abbrev=False, help="cancel an open, failed or verified intent"
    )
    intent_cancel.add_argument("--id", required=True)
    intent_cancel.add_argument("--reason", required=True)
    intent_cancel.add_argument("--json", action="store_true")

    intent_list = intent_sub.add_parser(
        "list", allow_abbrev=False, help="list intents with their latest ref and verdict"
    )
    intent_list.add_argument("--branch", help="branch filter (default: all branches)")
    intent_list.add_argument("--status", choices=sorted(intent_module.STATUSES))
    intent_list.add_argument("--limit", type=int, default=intent_module.INTENT_LIST_DEFAULT_LIMIT)
    intent_list.add_argument("--offset", type=int, default=0)
    intent_list.add_argument("--json", action="store_true")

    intent_events = intent_sub.add_parser(
        "events", allow_abbrev=False, help="list the append-only events of an intent"
    )
    intent_events.add_argument("--id", required=True)
    intent_events.add_argument("--limit", type=int, help="latest N events (default: all)")
    intent_events.add_argument("--json", action="store_true")


def _add_intent_links_and_hooks(intent_sub: argparse._SubParsersAction) -> None:
    intent_external_ref = intent_sub.add_parser(
        "external-ref", allow_abbrev=False, help="manage the Linear link of an intent"
    )
    intent_external_ref_sub = intent_external_ref.add_subparsers(
        dest="external_ref_command", required=True
    )
    intent_external_ref_set = intent_external_ref_sub.add_parser(
        "set", allow_abbrev=False, help="append an external_ref_set event"
    )
    intent_external_ref_set.add_argument("--id", required=True)
    intent_external_ref_set.add_argument("--ref", required=True)
    intent_external_ref_set.add_argument(
        "--provider",
        default=intent_module.EXTERNAL_REF_PROVIDER,
        choices=[intent_module.EXTERNAL_REF_PROVIDER],
    )
    intent_external_ref_set.add_argument(
        "--source",
        default="human",
        choices=sorted(intent_module.EXTERNAL_REF_SOURCES),
    )
    intent_external_ref_set.add_argument("--json", action="store_true")

    intent_hook = intent_sub.add_parser(
        "hook", allow_abbrev=False, help="read a hook payload from stdin"
    )
    intent_hook.add_argument("--tool", default="claude", choices=("claude", "opencode", "hermes"))
    intent_hook.add_argument("--repo", type=Path)


def _add_intent_parsers(sub: Any) -> None:
    intent_parser = sub.add_parser(
        "intent", allow_abbrev=False, help="create, check and verify ChangeIntents"
    )
    intent_sub = intent_parser.add_subparsers(dest="intent_command", required=True)

    _add_new_intent(intent_sub)
    _add_intent_checks(intent_sub)
    _add_intent_history(intent_sub)
    _add_intent_links_and_hooks(intent_sub)


def _add_local_checks(sub: argparse._SubParsersAction) -> None:
    check = sub.add_parser(
        "doctor", allow_abbrev=False, help="check paths, database location, git and secrets"
    )
    check.add_argument("--repo", type=Path, help="repository root (default: c5t-core)")
    check.add_argument("--json", action="store_true", help="machine-readable output")

    gate_parser = sub.add_parser("gate", allow_abbrev=False, help="run the engineering gates")
    gate_parser.add_argument(
        "--profile", default="c5t-core", help="gate profile (default: c5t-core)"
    )
    gate_parser.add_argument("--repo", type=Path, help="repository root (default: c5t-core)")
    gate_parser.add_argument("--config", type=Path, help="HARNESS_GATES.yaml path")
    gate_parser.add_argument("--json", type=Path, dest="json_path", help="write JSON report")
    gate_parser.add_argument("--md", type=Path, dest="md_path", help="write Markdown report")
    gate_parser.add_argument("--no-tests", action="store_true", help="skip pytest/coverage")


def _add_merge_commands(sub: argparse._SubParsersAction) -> None:
    merge_parser = sub.add_parser(
        "merge-check", allow_abbrev=False, help="check the branch merge range"
    )
    merge_parser.add_argument("--base", default="main", help="merge base ref (default: main)")
    merge_parser.add_argument(
        "--legacy-before", help="skip per-commit checks at or before this ref"
    )
    merge_parser.add_argument("--repo", type=Path, help="repository root (default: c5t-core)")
    merge_parser.add_argument("--json", action="store_true")

    merge_cmd = sub.add_parser(
        "merge",
        allow_abbrev=False,
        help="merge the current branch into main (human-only, local, no push)",
    )
    merge_cmd.add_argument("--branch", help="branch to merge (default: the current branch)")
    merge_cmd.add_argument("--base", default="main", help="merge target (default: main)")
    merge_cmd.add_argument("--tag", help="pre-merge tag (default: pre-merge-<branch>-<date>)")
    merge_cmd.add_argument("--repo", type=Path, help="repository root (default: c5t-core)")


def _add_attestation(sub: argparse._SubParsersAction) -> None:
    attest_parser = sub.add_parser(
        "attest", allow_abbrev=False, help="sign the D1 attestation in an interactive TTY"
    )
    attest_parser.add_argument("--id", required=True, dest="intent_id")
    attest_parser.add_argument("--base", default="HEAD")
    attest_parser.add_argument("--allowed-path", action="append", default=[])
    attest_parser.add_argument("--judge-cmd", help="command to run; default: intent's first test")
    attest_parser.add_argument("--passed", type=int, default=0)
    attest_parser.add_argument("--failed", type=int, default=0)
    attest_parser.add_argument("--reason", default="D1 base judge surface override")
    attest_parser.add_argument("--repo", type=Path)
    attest_parser.add_argument(
        "--mark-used", action="store_true", help="bind the signed record to HEAD"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="c5t", description="C5T Harness control plane", allow_abbrev=False
    )
    parser.add_argument("--version", action="version", version=f"c5t {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    _add_local_checks(sub)
    _add_merge_commands(sub)
    _add_attestation(sub)
    _add_intent_parsers(sub)

    ext_parser = sub.add_parser(
        "external-judge", allow_abbrev=False, help="judge a non-Python repo from main config"
    )
    ext_parser.add_argument("--repo", type=Path, required=True)
    ext_parser.add_argument("--base", default="main")
    ext_parser.add_argument("--commit", default="HEAD")
    ext_parser.add_argument("--kind", default="feature")
    ext_parser.add_argument("--json", action="store_true")

    db_parser = sub.add_parser(
        "db", allow_abbrev=False, help="inspect and apply database migrations"
    )
    db_sub = db_parser.add_subparsers(dest="db_command", required=True)
    db_status = db_sub.add_parser(
        "status", allow_abbrev=False, help="show applied and pending migrations"
    )
    db_status.add_argument("--json", action="store_true")
    db_migrate = db_sub.add_parser(
        "migrate", allow_abbrev=False, help="apply explicitly selected migrations"
    )
    db_migrate.add_argument("--apply", action="append", required=True, help="versions, e.g. 007")
    db_migrate.add_argument("--backup", type=Path, help="verified backup path outside the repo")
    db_migrate.add_argument("--repo", type=Path, help="repository root for backup boundary")
    db_migrate.add_argument("--json", action="store_true")
    _register_command_modules(sub)
    return parser


def _print_human(report: doctor.DoctorReport) -> None:
    print("C5T doctor")
    print(f"repo: {report.repo}")
    print(f"python: {report.python}")
    print(f"sqlite: {report.sqlite}")
    print(f"db: {report.db}")
    print(f"db_dir: {report.db_dir} ({'writable' if report.db_dir_writable else 'NOT writable'})")
    print(f"db_outside_repo: {'yes' if report.db_outside_repo else 'NO'}")
    print(f"git: {'yes' if report.git else 'no'}")
    print(f"secrets: {'none' if not report.secret_files else ', '.join(report.secret_files)}")
    print(f"status: {'OK' if report.ok else 'FAIL'}")


def _print_gate(report: gate.GateReport) -> None:
    print(report.to_markdown())
    status = "BLOCKED" if report.blocked else "PARTIAL" if report.partial else "PASS"
    print(f"gate: {status}")


def _run_external_judge(args: argparse.Namespace) -> int:
    result = external_judge.judge_external(
        args.repo.resolve(), base=args.base, commit=args.commit, kind=args.kind
    )
    print(json.dumps(result, indent=2) if args.json else json.dumps(result))
    return 0 if result.get("allowed") is True else 1


def _run_merge_check(args: argparse.Namespace) -> int:
    repo = (args.repo or paths.repo_root()).resolve()
    try:
        with closing(db.connect()) as conn:
            db.require_current_schema(conn)
            result = intent_module.merge_check(
                conn, repo=repo, base=args.base, legacy_before=args.legacy_before
            )
    except (db.MigrationError, intent_module.IntentError) as exc:
        print(f"c5t merge-check: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"{'ALLOW' if result.allowed else 'DENY'}: {result.reason}")
    return 0 if result.allowed else 1


def _run_doctor(args: argparse.Namespace) -> int:
    report = doctor.run(args.repo)
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        _print_human(report)
    return 0 if report.ok else 1


def _run_gate(args: argparse.Namespace) -> int:
    try:
        from . import gate as gate_module
    except ModuleNotFoundError:  # pragma: no cover - dependency-missing path
        print("c5t gate: missing PyYAML; install the dev extras", file=sys.stderr)
        return 2
    try:
        report = gate_module.run_gate(
            profile_name=args.profile,
            repo=args.repo,
            config_path=args.config,
            run_tests=not args.no_tests,
            json_path=args.json_path,
            md_path=args.md_path,
        )
    except gate_module.GateError as exc:
        print(f"c5t gate: {exc}", file=sys.stderr)
        return 2
    _print_gate(report)
    return 1 if report.blocked else 0


def _judge_tree(repo: Path, judge_cmd: str) -> tuple[str, int]:
    """Fix the tree first, then run the judge in a checkout of exactly that tree.

    Test code (a conftest, say) then cannot restage the live index into what gets signed.
    """
    tree = attest.write_tree(repo)
    with intent_module._staged_tree(repo, tree) as (root, _tree):  # pyright: ignore[reportPrivateUsage]
        proc = run_tool(
            shlex.split(judge_cmd, posix=os.name != "nt"), cwd=root, capture_output=True, text=True
        )
    return tree, proc.returncode


def _run_attest(args: argparse.Namespace) -> int:
    repo = (args.repo or paths.repo_root()).resolve()
    with closing(db.connect()) as conn:
        try:
            target = intent_module.get_intent(conn, args.intent_id)
        except intent_module.IntentNotFound as exc:
            print(f"c5t attest: {exc}", file=sys.stderr)
            return 2
    if target.status != "open":
        print(f"c5t attest: intent is {target.status}, not open", file=sys.stderr)
        return 2
    judge_cmd = args.judge_cmd or (target.tests[0] if target.tests else "")
    if not judge_cmd:
        print("c5t attest: no judge command", file=sys.stderr)
        return 2
    try:
        tree, exit_code = _judge_tree(repo, judge_cmd)
        path = attest.create_attestation(
            repo,
            attest.AttestationRequest(
                intent_id=args.intent_id,
                base_commit=intent_module.resolve_rev(repo, args.base),
                allowed_paths=list(args.allowed_path),
                judge_cmd=judge_cmd,
                exit_code=exit_code,
                passed=args.passed,
                failed=args.failed,
                reason=args.reason,
                tree_sha=tree,
            ),
        )
        if args.mark_used:
            attest.mark_used(repo, args.intent_id)
    except (
        attest.AttestError,
        intent_module.IntentError,
        subprocess.SubprocessError,
        OSError,
    ) as exc:
        print(f"c5t attest: {exc}", file=sys.stderr)
        return 2
    print(path)
    return 0


_S3_INTENT_COMMANDS = frozenset(
    {"list", "events", "external-ref", "show", "note", "reopen", "cancel", "verify"}
)


def _s3_json_requested(argv: Sequence[str]) -> bool:
    if "--json" not in argv or "intent" not in argv:
        return False
    return any(command in argv for command in _S3_INTENT_COMMANDS)


_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "doctor": _run_doctor,
    "gate": _run_gate,
    "intent": intent_cli.run,
    "attest": _run_attest,
    "merge-check": _run_merge_check,
    "merge": merge_module.run,
    "external-judge": _run_external_judge,
    "db": db_cli.run,
}


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        parser = build_parser()
    except ImportError as exc:
        print(f"c5t: cannot load command module: {exc}", file=sys.stderr)
        return 2
    try:
        args = parser.parse_args(raw)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        if code != 0 and _s3_json_requested(raw):
            intent_cli.emit_error("usage", "invalid arguments")
            return code
        raise
    handler = _HANDLERS.get(args.command) or getattr(args, "func", None)
    return handler(args) if handler is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
