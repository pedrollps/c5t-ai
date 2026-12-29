"""CLI handlers for the F0.4 ChangeIntent gate."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from . import canary, db, intent, paths


def _connect() -> Any:
    connection = db.connect()
    db.require_current_schema(connection)
    return closing(connection)


_S3_COMMANDS = frozenset(
    {"list", "events", "external-ref", "show", "note", "reopen", "cancel", "verify"}
)


def emit_error(code: str, message: str) -> None:
    """Write the stable JSON error envelope used by the S3 read/write APIs."""
    print(json.dumps({"ok": False, "error": {"code": code, "message": message}}, indent=2))


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, intent.InvalidExternalRef):
        return "invalid_external_ref"
    if isinstance(exc, db.PendingMigrationsError):
        return "pending_migrations"
    if isinstance(exc, intent.IntentNotFound):
        return "intent_not_found"
    if isinstance(exc, intent.IntentStatusError):
        return "intent_not_open"
    if isinstance(exc, intent.IntentValidationError):
        return "usage"
    if isinstance(exc, intent.GitError):
        return "git_ref_invalid"
    return "internal"


def _json_or_human(data: dict[str, object], as_json: bool, human: str) -> None:
    if as_json:
        print(json.dumps(data, indent=2))
    else:
        print(human)


def _metric_fields(args: argparse.Namespace) -> dict[str, str]:
    return {
        name: getattr(args, name) or ""
        for name in ("metric_name", "metric_unit", "baseline", "target", "comparator", "method")
    }


def _new(args: argparse.Namespace) -> int:
    if args.replace and not args.replace_reason:
        raise intent.IntentValidationError("--replace-reason is required with --replace")
    repo = (args.repo or paths.repo_root()).resolve()
    spec = intent.IntentSpec(
        kind=args.kind,
        title=args.title,
        scope=tuple(args.scope or ()),
        hypothesis=args.hypothesis or "",
        evidence=args.evidence or "",
        tests=tuple(args.test or ()),
        risk=args.risk,
        **_metric_fields(args),
    )
    with _connect() as conn:
        created = intent.new_intent(
            conn,
            spec,
            replace=args.replace,
            replace_reason=args.replace_reason,
            repo=repo,
        )
    _json_or_human(
        created.to_dict(),
        args.json,
        f"intent: {created.intent_id}\nkind: {created.kind}\nscope: {', '.join(created.scope)}",
    )
    return 0


def _check_one(conn: Any, path: str, repo: Path, branch: str) -> intent.CheckResult:
    try:
        return intent.check_path(conn, path, repo=repo, branch=branch)
    except intent.IntentNotFound:
        return intent.CheckResult(False, "no open intent", None, path)


def _check_paths(conn: Any, target_paths: list[str], repo: Path, branch: str) -> intent.CheckResult:
    if not target_paths:
        raise intent.IntentValidationError("--path or --staged is required")
    result = _check_one(conn, target_paths[0], repo, branch)
    if not result.allowed:
        return result
    for path in target_paths[1:]:
        result = _check_one(conn, path, repo, branch)
        if not result.allowed:
            return result
    return result


def _check_all(conn: Any, args: argparse.Namespace, repo: Path, branch: str) -> intent.CheckResult:
    if args.staged and args.path:
        raise intent.IntentValidationError("--staged and --path cannot be combined")
    if args.staged:
        try:
            return intent.check_staged(conn, repo=repo, branch=branch)
        except intent.IntentNotFound:
            return intent.CheckResult(False, "no open intent", None, "")
    if not args.path:
        raise intent.IntentValidationError("--path or --staged is required")
    return _check_paths(conn, args.path, repo, branch)


def _check(args: argparse.Namespace) -> int:
    repo = (args.repo or paths.repo_root()).resolve()
    branch = intent.current_branch(repo)
    with _connect() as conn:
        result = _check_all(conn, args, repo, branch)
    _json_or_human(
        result.to_dict(), args.json, f"{'ALLOW' if result.allowed else 'DENY'}: {result.reason}"
    )
    return 0 if result.allowed else 1


def _verify(args: argparse.Namespace) -> int:
    repo = (args.repo or paths.repo_root()).resolve()
    branch = intent.current_branch(repo)
    with _connect() as conn:
        result = intent.verify_intent(
            conn, args.id, repo=repo, base=args.base, runner=intent.run_command, branch=branch
        )
    _json_or_human(
        result.to_dict(),
        args.json,
        f"intent: {result.intent_id}\nstatus: {result.status}\ndetail: {result.detail}",
    )
    if result.status == "verified":
        return 0
    if result.status == "failed":
        return 1
    if result.status == "error" and result.reason == "git_ref_invalid":
        return 4
    return 3


def _show(args: argparse.Namespace) -> int:
    with _connect() as conn:
        found = intent.get_intent(conn, args.id)
    _json_or_human(
        found.to_dict(),
        args.json,
        f"intent: {found.intent_id}\nstatus: {found.status}\nkind: {found.kind}"
        f"\ntitle: {found.title}\nscope: {', '.join(found.scope)}\ndetail: {found.detail}",
    )
    return 0


def _reopen(args: argparse.Namespace) -> int:
    repo = (args.repo or paths.repo_root()).resolve()
    branch = intent.current_branch(repo)
    with _connect() as conn:
        found = intent.reopen_intent(conn, args.id, reason=args.reason, branch=branch)
    _json_or_human(
        found.to_dict(),
        args.json,
        f"intent: {found.intent_id}\nstatus: {found.status}\ndetail: {found.detail}",
    )
    return 0


def _note(args: argparse.Namespace) -> int:
    with _connect() as conn:
        note = intent.note_intent(conn, args.id, text=args.text)
    _json_or_human(
        note.to_dict(),
        args.json,
        f"note: {note.text}\nintent: {note.intent_id}\nevent: {note.event_id}\nts: {note.ts}",
    )
    return 0


def _cancel(args: argparse.Namespace) -> int:
    with _connect() as conn:
        found = intent.cancel_intent(conn, args.id, reason=args.reason)
    _json_or_human(
        found.to_dict(),
        args.json,
        f"intent: {found.intent_id}\nstatus: {found.status}\ndetail: {found.detail}",
    )
    return 0


def _list(args: argparse.Namespace) -> int:
    with _connect() as conn:
        page = intent.list_intents(
            conn,
            branch=args.branch,
            status=args.status,
            limit=args.limit,
            offset=args.offset,
        )
    if args.json:
        print(json.dumps(page.to_dict(), indent=2))
    else:
        for item in page.intents:
            print(
                f"{item['intent_id']}  {item['status']}  {item['branch'] or '-'}  {item['title']}"
            )
        print(f"total: {page.total}")
    return 0


def _events(args: argparse.Namespace) -> int:
    with _connect() as conn:
        events = intent.intent_events(conn, args.id, limit=args.limit)
    if args.json:
        payload: dict[str, object] = {
            "intent_id": args.id,
            "events": [event.to_dict() for event in events],
        }
        print(json.dumps(payload, indent=2))
    else:
        for event in events:
            print(f"{event.event_id}  {event.ts}  {event.action}")
    return 0


def _external_ref_set(args: argparse.Namespace) -> int:
    with _connect() as conn:
        result = intent.external_ref_set(conn, args.id, value=args.ref, source=args.source)
    _json_or_human(
        result.to_dict(),
        args.json,
        f"intent: {result.intent_id}\nref: {result.provider} · {result.external_id}"
        f"\nevent: {result.event_id}\nts: {result.ts}",
    )
    return 0


def _eval_hook(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        raise intent.IntentValidationError("empty hook payload")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise intent.IntentValidationError("payload must be a JSON object")
    payload = cast(dict[str, object], parsed)
    try:
        decision = canary.check(payload)
    except Exception as exc:  # noqa: BLE001 - a canary failure must deny, not allow
        detail = f": {exc}" if isinstance(exc, canary.CanaryConfigError) else ""
        print(
            f"BLOCKED by C5T: canary check error ({type(exc).__name__}{detail})",
            file=sys.stderr,
        )
        return 2
    if decision is not None:
        print(f"BLOCKED by C5T: {decision.reason}", file=sys.stderr)
        return 2
    repo = (args.repo or paths.repo_root()).resolve()
    branch = intent.current_branch(repo)
    with _connect() as conn:
        result = intent.check_hook_payload(
            conn,
            payload,
            repo=repo,
            branch=branch,
            host=args.tool,
        )
    if result.allowed:
        return 0
    print(f"BLOCKED by C5T: {result.reason}", file=sys.stderr)
    return 2


def _hook(args: argparse.Namespace) -> int:
    try:
        return _eval_hook(args)
    except (
        json.JSONDecodeError,
        UnicodeError,
        intent.IntentError,
        db.MigrationError,
        sqlite3.Error,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"BLOCKED by C5T: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(
            f"BLOCKED by C5T: unexpected internal error ({type(exc).__name__}): {exc}",
            file=sys.stderr,
        )
        return 2


def run(args: argparse.Namespace) -> int:
    """Dispatch one `c5t intent` subcommand."""
    handlers = {
        "new": _new,
        "check": _check,
        "verify": _verify,
        "show": _show,
        "reopen": _reopen,
        "note": _note,
        "cancel": _cancel,
        "list": _list,
        "events": _events,
        "external-ref": _external_ref_set,
        "hook": _hook,
    }
    handler = handlers.get(args.intent_command)
    if handler is None:
        print("c5t intent: missing subcommand", file=sys.stderr)
        return 2
    try:
        return handler(args)
    except (intent.IntentError, db.MigrationError, sqlite3.Error, OSError) as exc:
        if getattr(args, "json", False) and args.intent_command in _S3_COMMANDS:
            emit_error(_error_code(exc), str(exc))
            return 2
        print(f"c5t intent: {exc}", file=sys.stderr)
        return 2
