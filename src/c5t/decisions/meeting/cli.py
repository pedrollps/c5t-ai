"""c5t-decisions: command line for the F3 meeting cycle and the requirement book.

    c5t-decisions --root .c5t/decisions open --id M1 --question "..." --seats seats.json \
        --requirement R-OS
    c5t-decisions --root ... post M1 envelopes.json [--receipt-index receipts.json]
    c5t-decisions --root ... status M1
    c5t-decisions --root ... close M1
    c5t-decisions --root ... draft R-OS --criterion-file r-os.toml [--stl "..."]
    c5t-decisions --root ... decide M1 --choice O2 --name the owner --reason "..." \
        --adr-number 45 --lock R-OS [--key-env C5T_DECISION_KEY]
    c5t-decisions --root ... check R-OS --criterion-file worktree-block.toml
    c5t-decisions --root ... adr M1 | export-memory M1 --out items.json | claims M1
    c5t-decisions --root ... verify
    c5t-decisions --root ... stage open|say|note|ask|goto|req|make-plan|... (see stage_cli)

Every command prints one JSON object (``adr`` prints the record). Exit 0 on success, 1 when
``check`` finds a blocking FAIL or ``verify`` a broken chain, 2 on bad input.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from c5t.core.hashing import sha256_bytes, sha256_json

from . import __version__, stage_cli, stage_handoff
from .adr import adr_id, render_adr
from .claims import claims
from .decision import Approver, Decision, decide, sign, verify_signature
from .envelopes import Envelope
from .errors import DecisionsError
from .meeting import Meeting, ReceiptLookup
from .memory_export import memory_items
from .receipts import verify
from .seats import Seat
from .store import Store, read_json, write_json

Result = tuple[Any, int]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-decisions", description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="state folder, outside the worktree")
    sub = parser.add_subparsers(dest="command", required=True)
    op = sub.add_parser("open", help="open a meeting")
    op.add_argument("--id", required=True)
    op.add_argument("--question", required=True)
    op.add_argument("--seats", required=True, help="JSON list of seats")
    op.add_argument("--requirement", action="append", default=[], help="agenda requirement")
    op.add_argument("--max-rounds", type=int, default=3)
    op.add_argument("--external-ref", default="", help="Linear issue that owns the macro")
    op.add_argument("--notes", help="a plan stage's notes.json: shown, unconfirmed")
    post = sub.add_parser("post", help="post one envelope or a JSON list of them")
    post.add_argument("meeting")
    post.add_argument("envelopes")
    post.add_argument("--receipt-index", help='JSON {"receipt id": "PASS", ...}')
    sub.add_parser("status", help="where the meeting stands").add_argument("meeting")
    close = sub.add_parser("close", help="end an open meeting with DEADLOCK")
    close.add_argument("meeting")
    close.add_argument("--reason", default="")
    for name in ("draft", "check"):
        req = sub.add_parser(name, help=f"{name} a requirement (criteria.toml block)")
        req.add_argument("requirement")
        req.add_argument("--criterion-file", required=True)
        req.add_argument("--stl", default="")
    _decide_parser(sub)
    for name in ("adr", "claims"):
        sub.add_parser(name, help=f"print the meeting's {name}").add_argument("meeting")
    export = sub.add_parser("export-memory", help="write items.json for c5t-memory add")
    export.add_argument("meeting")
    export.add_argument("--out", required=True)
    export.add_argument("--scope", default="")
    sig = sub.add_parser("verify", help="check the receipt chain (and a signature)")
    sig.add_argument("--meeting", help="also check this decision's HMAC signature")
    sig.add_argument("--key-env", help="environment variable holding the signing key")
    stage_cli.add_parser(sub)
    return parser


def _decide_parser(sub: Any) -> None:
    dec = sub.add_parser("decide", help="record the decision, lock requirements, write the ADR")
    dec.add_argument("meeting")
    dec.add_argument("--choice", required=True, help="option id or 'defer'")
    dec.add_argument("--approver", default="owner", choices=[a.value for a in Approver])
    dec.add_argument("--name", required=True, help="who approved")
    dec.add_argument("--reason", required=True)
    dec.add_argument("--adr-number", type=int, required=True)
    dec.add_argument("--lock", action="append", default=[], help="requirement to LOCK")
    dec.add_argument(
        "--new-text",
        action="append",
        default=[],
        metavar="REQ=FILE",
        help="new criteria block for a LOCKED requirement this decision changes (relock)",
    )
    dec.add_argument("--accept-fail", action="store_true")
    dec.add_argument("--key-env", help="environment variable holding the HMAC key (D3)")


def _key(name: str | None) -> bytes:
    if not name:
        return b""
    value = os.environ.get(name, "")
    if not value:
        raise DecisionsError(
            f"environment variable {name} is empty: set it to your decision key in this terminal "
            "(c5t never stores it), then run the command again; in a workflow, c5t-flows resume RUN"
        )
    return value.encode()


def _lookup(path: str | None) -> ReceiptLookup | None:
    if not path:
        return None
    index = read_json(Path(path))
    return lambda ref: index.get(ref)


def _open(store: Store, args: argparse.Namespace) -> Result:
    seats = tuple(Seat.from_dict(row) for row in read_json(Path(args.seats)))
    meeting = Meeting(
        args.id,
        args.question,
        seats,
        requirements=tuple(args.requirement),
        max_rounds=args.max_rounds,
        external_ref=args.external_ref,
        notes=tuple(stage_handoff.load_notes(Path(args.notes))) if args.notes else (),
    )
    store.create_meeting(meeting)
    store.receipts.append(
        {"kind": "open", "meeting": meeting.id, "meeting_sha256": sha256_json(meeting.to_dict())}
    )
    return meeting.status(), 0


def _post(store: Store, args: argparse.Namespace) -> Result:
    meeting = store.load_meeting(args.meeting, _lookup(args.receipt_index))
    rows = read_json(Path(args.envelopes))
    posted = []
    for row in rows if isinstance(rows, list) else [rows]:
        before = len(meeting.envelopes)
        env = meeting.post(Envelope.from_dict(row), now=time.time())
        if len(meeting.envelopes) > before:
            _envelope_receipt(store, meeting, env)
        posted.append(env.id)
    store.save_meeting(meeting)
    return {"posted": posted, **meeting.status()}, 0


def _envelope_receipt(store: Store, meeting: Meeting, env: Envelope) -> None:
    kind = "deadlock" if env.kind.value == "DEADLOCK" else "envelope"
    store.receipts.append(
        {
            "kind": kind,
            "meeting": meeting.id,
            "envelope": env.id,
            "envelope_kind": env.kind.value,
            "round": env.round,
            "seat": env.seat,
        }
    )


def _status(store: Store, args: argparse.Namespace) -> Result:
    return store.load_meeting(args.meeting).status(), 0


def _close(store: Store, args: argparse.Namespace) -> Result:
    meeting = store.load_meeting(args.meeting)
    env = meeting.close(args.reason, now=time.time())
    _envelope_receipt(store, meeting, env)
    store.save_meeting(meeting)
    return meeting.status(), 0


def _criterion(args: argparse.Namespace) -> str:
    return Path(args.criterion_file).read_text("utf-8")


def _draft(store: Store, args: argparse.Namespace) -> Result:
    book = store.load_book()
    req = book.draft(args.requirement, _criterion(args), args.stl)
    store.save_book(book)
    store.receipts.append(
        {"kind": "draft", "requirement": req.id, "revision": req.revision, "sha256": req.sha256}
    )
    return req.to_dict(), 0


def _check(store: Store, args: argparse.Namespace) -> Result:
    outcome = store.load_book().check(args.requirement, _criterion(args), args.stl)
    return outcome.to_dict(), 1 if outcome.blocking else 0


def _decide(store: Store, args: argparse.Namespace) -> Result:
    meeting = store.load_meeting(args.meeting)
    decision = Decision(
        meeting_id=meeting.id,
        choice=args.choice,
        approver=Approver(args.approver),
        approver_name=args.name,
        reason=args.reason,
        decided_at=time.time(),
        locks=tuple(args.lock),
        accept_fail=args.accept_fail,
    )
    key = _key(args.key_env)
    decision = decide(meeting, sign(decision, key) if key else decision)
    record = adr_id(args.adr_number)
    book = store.load_book()
    _lock_all(book, decision, record, _new_texts(args.new_text))
    text = render_adr(args.adr_number, meeting, decision, book)
    path = store.write_adr(record, text)  # first: a clash here leaves nothing half saved
    store.save_book(book)
    store.save_decision(decision, args.adr_number)
    _decision_receipts(store, decision, book, record, text)
    return {"adr": record, "path": str(path), "accepted": decision.accepted}, 0


def _new_texts(rows: list[str]) -> dict[str, str]:
    texts = {}
    for row in rows:
        req_id, sep, path = row.partition("=")
        if not sep:
            raise DecisionsError(f"--new-text takes REQ=FILE, got {row!r}")
        texts[req_id] = Path(path).read_text("utf-8")
    return texts


def _lock_all(book: Any, decision: Decision, record: str, texts: dict[str, str]) -> None:
    extra = sorted(set(texts) - set(decision.locks))
    if extra:
        raise DecisionsError(f"--new-text for {extra}, which this decision does not lock")
    for req_id in decision.locks:
        if req_id in texts:
            old = book.get(req_id)
            book.relock(req_id, texts[req_id], old.stl, decision, record)
        else:
            book.lock(req_id, decision, record)


def _decision_receipts(store: Store, decision: Decision, book: Any, record: str, text: str) -> None:
    store.receipts.append(
        {
            "kind": "decision",
            "meeting": decision.meeting_id,
            "choice": decision.choice,
            "approver": decision.approver.value,
            "decision_sha256": sha256_bytes(decision.payload()),
            "signed": bool(decision.signature),
        }
    )
    for req_id in decision.locks:
        req = book.get(req_id)
        store.receipts.append(
            {"kind": "lock", "requirement": req.id, "sha256": req.sha256, "adr": record}
        )
    store.receipts.append({"kind": "adr", "adr": record, "sha256": sha256_bytes(text.encode())})


def _decided(store: Store, meeting_id: str) -> tuple[Meeting, Decision, int, Any, str]:
    meeting = store.load_meeting(meeting_id)
    decision, number = store.load_decision(meeting_id)
    book = store.load_book()
    return meeting, decision, number, book, render_adr(number, meeting, decision, book)


def _adr(store: Store, args: argparse.Namespace) -> Result:
    return _decided(store, args.meeting)[4], 0


def _claims(store: Store, args: argparse.Namespace) -> Result:
    meeting, decision, number, book, text = _decided(store, args.meeting)
    return {"claims": claims(number, meeting, decision, book, text, __version__)}, 0


def _export(store: Store, args: argparse.Namespace) -> Result:
    meeting, decision, number, book, _ = _decided(store, args.meeting)
    items = memory_items(number, meeting, decision, book, args.scope)
    write_json(Path(args.out), {"items": items})
    return {"written": len(items), "out": args.out}, 0


def _verify(store: Store, args: argparse.Namespace) -> Result:
    path = store.receipts.path
    problems = verify(path) if path.exists() else []
    result: dict[str, Any] = {"ok": not problems, "problems": problems}
    if args.meeting:
        decision, _ = store.load_decision(args.meeting)
        result["signature_ok"] = verify_signature(decision, _key(args.key_env))
        result["ok"] = result["ok"] and result["signature_ok"]
    return result, 0 if result["ok"] else 1


STAGE_RECEIPTS = {
    "open": "stage_open",
    "req-lock": "stage_lock",
    "req-unlock": "stage_unlock",
    "make-plan": "stage_make_plan",
    "approve-plan": "stage_approve_plan",
    "execute": "stage_execute",
    "judge": "stage_judge",
}


def _stage(store: Store, args: argparse.Namespace) -> Result:
    result, code = stage_cli.run(store.root, args)
    command = args.stage_command
    if command == "req" and args.req_command in ("lock", "unlock"):
        command = f"req-{args.req_command}"
    if command in STAGE_RECEIPTS:
        row = {"kind": STAGE_RECEIPTS[command], "stage": args.stage}
        if command.startswith("req-"):
            row["requirement"] = args.req
        store.receipts.append(row)
    return result, code


COMMANDS: dict[str, Callable[[Store, argparse.Namespace], Result]] = {
    "open": _open,
    "post": _post,
    "status": _status,
    "close": _close,
    "draft": _draft,
    "check": _check,
    "decide": _decide,
    "adr": _adr,
    "claims": _claims,
    "export-memory": _export,
    "verify": _verify,
    "stage": _stage,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        result, code = COMMANDS[args.command](Store(Path(args.root).resolve()), args)
    except (DecisionsError, OSError, KeyError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    if isinstance(result, str):
        sys.stdout.write(result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    return code
