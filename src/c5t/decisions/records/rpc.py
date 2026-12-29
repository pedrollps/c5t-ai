"""B10/F1.1: ``c5t rpc`` -- JSON-RPC 2.0 over stdin/stdout, the single writer.

One request per line (UTF-8 JSON, newline-terminated); one response line per request.
No port, no threads, no child processes: requests run one at a time on one connection,
and the process exits when stdin closes.

Methods: exactly ``decisions_cli.METHODS`` (decision.get, decision.ready, assumption.set,
decision.reevaluate, decision.decide); anything else is -32601. ``decision.decide`` runs
the same ``decisions.transition`` presence-receipt check as the CLI.

Limits (ADR-0017 item 5, ADR-0022 item 5): a frame over MAX_FRAME bytes, invalid UTF-8,
invalid JSON, a non-object request, a missing/huge id, a non-string param or a response
over MAX_FRAME all become JSON-RPC errors; the loop never crashes on input. A request that
runs past its timeout is interrupted inside SQLite and rolled back (-32001).
Deviation from JSON-RPC 2.0: notifications (no id) and batches are refused, so every
write gets an answer.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing
from typing import IO, Any, Final, cast

from c5t.core import db

from . import decisions, decisions_cli

MAX_FRAME: Final[int] = 64 * 1024
MAX_ID_CHARS: Final[int] = 128
MAX_INT_ID: Final[int] = 2**53
TIMEOUT_S: Final[float] = 5.0
PROGRESS_STEPS: Final[int] = 1000

PARSE_ERROR: Final[int] = -32700
INVALID_REQUEST: Final[int] = -32600
METHOD_NOT_FOUND: Final[int] = -32601
INVALID_PARAMS: Final[int] = -32602
INTERNAL_ERROR: Final[int] = -32603
DECISION_REFUSED: Final[int] = -32000
TIMEOUT: Final[int] = -32001

RequestId = str | int | None


class RpcError(Exception):
    def __init__(self, code: int, message: str, request_id: RequestId = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id


def error(request_id: RequestId, code: int, message: str) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _valid_id(value: object) -> bool:
    if isinstance(value, str):
        return len(value) <= MAX_ID_CHARS
    return type(value) is int and abs(value) <= MAX_INT_ID


def _parse(frame: bytes) -> object:
    try:
        text = frame.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RpcError(PARSE_ERROR, "invalid UTF-8") from exc
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as exc:  # ValueError covers huge-integer literals
        raise RpcError(PARSE_ERROR, "invalid JSON") from exc


def _check_request(request: object) -> tuple[RequestId, str, object]:
    if not isinstance(request, dict):
        raise RpcError(INVALID_REQUEST, "request must be one JSON object (no batches)")
    fields = cast(dict[str, object], request)
    request_id = fields.get("id")
    if not _valid_id(request_id):
        raise RpcError(
            INVALID_REQUEST, f"id must be a string <= {MAX_ID_CHARS} chars or |int| <= 2**53"
        )
    valid_id = cast(RequestId, request_id)
    if fields.get("jsonrpc") != "2.0":
        raise RpcError(INVALID_REQUEST, "jsonrpc must be '2.0'", valid_id)
    method = fields.get("method")
    if not isinstance(method, str) or method not in decisions_cli.METHODS:
        raise RpcError(METHOD_NOT_FOUND, "method not found", valid_id)
    return valid_id, method, fields.get("params", {})


def _dispatch(
    conn: sqlite3.Connection, method: str, params: object, timeout_s: float, steps: int
) -> dict[str, object]:
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), steps)
    try:
        return decisions_cli.call(conn, method, params, "rpc")
    except sqlite3.OperationalError as exc:
        if time.monotonic() >= deadline:
            raise RpcError(TIMEOUT, "request timed out") from exc
        raise
    finally:
        conn.set_progress_handler(None, 0)
        if conn.in_transaction:  # the interrupt can also hit the ROLLBACK itself
            conn.execute("ROLLBACK")


def handle(
    conn: sqlite3.Connection,
    frame: bytes,
    *,
    timeout_s: float = TIMEOUT_S,
    steps: int = PROGRESS_STEPS,
) -> dict[str, object]:
    """One frame in, one response out; every failure is a JSON-RPC error object."""
    request_id: RequestId = None
    try:
        request_id, method, params = _check_request(_parse(frame))
        result = _dispatch(conn, method, params, timeout_s, steps)
    except RpcError as exc:
        return error(
            exc.request_id if exc.request_id is not None else request_id, exc.code, exc.message
        )
    except decisions_cli.ParamsError as exc:
        return error(request_id, INVALID_PARAMS, str(exc))
    except decisions.DecisionError as exc:
        return error(request_id, DECISION_REFUSED, str(exc))
    except Exception:  # noqa: BLE001 - never crash the single writer; no internals leak
        return error(request_id, INTERNAL_ERROR, "internal error")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _encode(response: dict[str, object]) -> bytes:
    data = json.dumps(response, separators=(",", ":"), sort_keys=True, default=str).encode()
    if len(data) > MAX_FRAME:
        request_id: Any = response.get("id")
        data = json.dumps(error(request_id, INTERNAL_ERROR, "response too large")).encode()
    return data + b"\n"


def _drain(stream: IO[bytes]) -> None:
    while chunk := stream.readline(MAX_FRAME):
        if chunk.endswith(b"\n"):
            return


def serve(
    conn: sqlite3.Connection,
    stdin: IO[bytes],
    stdout: IO[bytes],
    *,
    timeout_s: float = TIMEOUT_S,
    steps: int = PROGRESS_STEPS,
) -> int:
    """Answer frames until EOF; returns 0."""
    while frame := stdin.readline(MAX_FRAME + 1):
        if len(frame) > MAX_FRAME and not frame.endswith(b"\n"):
            _drain(stdin)
            response = error(None, INVALID_REQUEST, f"frame larger than {MAX_FRAME} bytes")
        elif not frame.strip():
            continue
        else:
            response = handle(conn, frame, timeout_s=timeout_s, steps=steps)
        stdout.write(_encode(response))
        stdout.flush()
    return 0


def run(_args: argparse.Namespace) -> int:
    try:
        with closing(db.connect()) as conn:
            db.require_current_schema(conn)
            return serve(conn, sys.stdin.buffer, sys.stdout.buffer)
    except db.MigrationError as exc:
        print(f"c5t rpc: {exc}", file=sys.stderr)
        return 2


def register(sub: Any) -> None:
    parser = sub.add_parser(
        "rpc", allow_abbrev=False, help="JSON-RPC 2.0 over stdio (single writer, no port)"
    )
    parser.set_defaults(func=run)
