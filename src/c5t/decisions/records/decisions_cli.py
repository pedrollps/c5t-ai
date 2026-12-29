"""B10: ``c5t decision`` commands and the method table ``c5t rpc`` shares.

CLI and RPC call the same ``METHODS`` table, so parity holds by construction:

    decision.get         decision show        decision + options + assumptions + evidence
    decision.ready       decision ready       PROPOSED -> READY
    assumption.set       decision assume      create/update one assumption
    decision.reevaluate  decision reevaluate  flag for review / open a successor
    decision.decide      decision decide      READY -> DECIDED with a presence receipt

Every value is a string. ``actor`` is optional and defaults to the configured operator;
it is recorded as ``human`` only when it equals ``C5T_OPERATOR_ID`` and no agent marker
(``policy.AGENT_ENV_MARKERS``) is set, so an agent passing the operator's id is an ``agent``.
The presence
receipt is the guard for ``decide`` (CONTRACT threat model F0.1), on both surfaces.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Final, cast

from c5t.core import db, policy

from . import decisions

Params = dict[str, str]
Handler = Callable[[sqlite3.Connection, Params, decisions.Actor], dict[str, object]]


class ParamsError(ValueError):
    """Missing, unknown or non-string parameters."""


@dataclass(frozen=True)
class Method:
    handler: Handler
    required: frozenset[str]
    optional: frozenset[str] = frozenset({"actor"})


def _assumption(params: Params) -> decisions.Assumption:
    return decisions.Assumption(
        name=params["name"],
        value=params["value"],
        unit=params.get("unit", ""),
        source=params["source"],
        confidence=params["confidence"],
        run_id=params.get("run_id", ""),
    )


def _get(conn: sqlite3.Connection, params: Params, _actor: decisions.Actor) -> dict[str, object]:
    return decisions.show(conn, params["decision_id"])


def _ready(conn: sqlite3.Connection, params: Params, actor: decisions.Actor) -> dict[str, object]:
    reason = params.get("reason", "")
    return decisions.transition(conn, params["decision_id"], "READY", actor=actor, reason=reason)


def _assume(conn: sqlite3.Connection, params: Params, actor: decisions.Actor) -> dict[str, object]:
    return decisions.set_assumption(conn, params["decision_id"], _assumption(params), actor=actor)


def _reevaluate(
    conn: sqlite3.Connection, params: Params, actor: decisions.Actor
) -> dict[str, object]:
    return decisions.reevaluate(conn, params["decision_id"], actor=actor, reason=params["reason"])


def _decide(conn: sqlite3.Connection, params: Params, actor: decisions.Actor) -> dict[str, object]:
    return decisions.transition(
        conn,
        params["decision_id"],
        "DECIDED",
        actor=actor,
        receipt_id=params["receipt_id"],
        reason=params["rationale"],
    )


METHODS: Final[dict[str, Method]] = {
    "decision.get": Method(_get, frozenset({"decision_id"}), frozenset()),
    "decision.ready": Method(_ready, frozenset({"decision_id"}), frozenset({"actor", "reason"})),
    "assumption.set": Method(
        _assume,
        frozenset({"decision_id", "name", "value", "source", "confidence"}),
        frozenset({"actor", "unit", "run_id"}),
    ),
    "decision.reevaluate": Method(_reevaluate, frozenset({"decision_id", "reason"})),
    "decision.decide": Method(_decide, frozenset({"decision_id", "receipt_id", "rationale"})),
}


def actor_for(params: Params, source: str) -> decisions.Actor:
    actor_id = params.get("actor") or policy.operator_id()
    agent = any(os.environ.get(name) for name in policy.AGENT_ENV_MARKERS)
    kind = "human" if actor_id == policy.operator_id() and not agent else "agent"
    return decisions.Actor(kind, actor_id, source)


def check_params(method: Method, params: object) -> Params:
    if not isinstance(params, dict):
        raise ParamsError("params must be an object")
    given = cast(dict[object, object], params)
    keys = set(given)
    if missing := method.required - keys:
        raise ParamsError(f"missing params: {sorted(missing)}")
    if unknown := keys - method.required - method.optional:
        raise ParamsError(f"unknown params: {sorted(map(str, unknown))}")
    checked = {key: value for key, value in given.items() if isinstance(value, str)}
    if len(checked) != len(given):
        raise ParamsError("every param must be a string")
    return cast(Params, checked)


def call(conn: sqlite3.Connection, name: str, params: object, source: str) -> dict[str, object]:
    """Validate params and run one method; DecisionError/ParamsError propagate."""
    method = METHODS[name]
    checked = check_params(method, params)
    return method.handler(conn, checked, actor_for(checked, source))


def run(args: argparse.Namespace) -> int:
    method = METHODS[args.method]
    wanted = method.required | method.optional
    params = {
        key: value for key, value in vars(args).items() if key in wanted and value is not None
    }
    try:
        with closing(db.connect()) as conn:
            db.require_current_schema(conn)
            result = call(conn, args.method, params, "cli")
    except db.MigrationError as exc:
        print(f"c5t decision: {exc}", file=sys.stderr)
        return 2
    except decisions.DecisionError as exc:
        print(f"c5t decision: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _sub(parent: Any, name: str, method: str, help_text: str) -> argparse.ArgumentParser:
    parser: argparse.ArgumentParser = parent.add_parser(name, allow_abbrev=False, help=help_text)
    parser.add_argument("--id", required=True, dest="decision_id")
    if "actor" in METHODS[method].optional:
        parser.add_argument("--actor", help="actor id (default: C5T_OPERATOR_ID)")
    parser.set_defaults(func=run, method=method)
    return parser


def register(sub: Any) -> None:
    parser = sub.add_parser(
        "decision", allow_abbrev=False, help="show, assume, reevaluate and decide decisions"
    )
    commands = parser.add_subparsers(dest="decision_command", required=True)
    _sub(commands, "show", "decision.get", "decision + options + assumptions + evidence")
    ready = _sub(commands, "ready", "decision.ready", "move PROPOSED -> READY")
    ready.add_argument("--reason")
    assume = _sub(commands, "assume", "assumption.set", "create or update an assumption")
    assume.add_argument("--name", required=True)
    assume.add_argument("--value", required=True)
    assume.add_argument("--unit", help="unit string, e.g. rad/s (empty: dimensionless)")
    assume.add_argument("--source", required=True)
    assume.add_argument("--confidence", required=True, choices=sorted(decisions.CONFIDENCES))
    assume.add_argument("--run-id", dest="run_id", help="required for COMPUTED")
    reevaluate = _sub(commands, "reevaluate", "decision.reevaluate", "flag for review")
    reevaluate.add_argument("--reason", required=True)
    decide = _sub(commands, "decide", "decision.decide", "READY -> DECIDED with a receipt")
    decide.add_argument("--receipt", required=True, dest="receipt_id")
    decide.add_argument("--rationale", required=True)
