"""Sends a Codex, Antigravity or Pi tool call to the c5t scope hook and answers, failing closed.

    c5t-hook-shim --harness codex|agy|pi [--log FILE] -- <c5t hook command...>

The tool sends its own JSON on stdin. The shim turns it into c5t.hook.call.v1 (hook_calls.py),
denies at once a call that touches a harness's config or the hook (hook_guard.py), else pipes
the call to the c5t scope hook and allows it only when the hook exits 0. Anything else (hook
refuses, crashes, times out, is missing, or the input is unreadable) is a deny, written the
way each tool understands:
  codex: exit 2 with the reason on stderr (documented block)
  agy:   exit 0 with {"decision": "deny"} on stdout (agy treats a crash as allow)
  pi:    exit 0 with {"decision": "deny"} on stdout (the c5t Pi extension blocks on anything
         but exit 0 with "allow")
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .hook_calls import normalize
from .hook_guard import refusal

HOOK_TIMEOUT_S = 20


def ask_hook(hook_argv: list[str], call: dict[str, Any]) -> tuple[bool, str]:
    if not hook_argv:
        return False, "no c5t hook command given"
    try:
        done = subprocess.run(  # noqa: S603 - hook argv from the installed hook entry, no shell
            hook_argv,
            input=json.dumps(call),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=HOOK_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"c5t hook did not run: {type(exc).__name__}"
    if done.returncode == 0:
        return True, ""
    reason = (done.stderr or done.stdout).strip()[-300:] or f"c5t hook exit {done.returncode}"
    return False, reason


def answer(harness: str, allowed: bool, reason: str) -> int:
    if harness in ("agy", "pi"):
        out = {"decision": "allow"} if allowed else {"decision": "deny", "reason": reason}
        print(json.dumps(out))
        return 0
    if allowed:
        return 0
    print(f"c5t scope hook: {reason}", file=sys.stderr)
    return 2


def decide(harness: str, stdin_text: str, hook_argv: list[str]) -> tuple[bool, str, dict]:
    try:
        payload = json.loads(stdin_text)
        if not isinstance(payload, dict):
            raise ValueError("payload is not an object")
        call = normalize(harness, payload)
    except Exception as exc:
        return False, f"unreadable hook input: {type(exc).__name__}", {}
    guarded = refusal(call, [sys.argv[0], *hook_argv[:1]])
    if guarded:
        return False, guarded, call
    allowed, reason = ask_hook(hook_argv, call)
    return allowed, reason, call


def main(argv: list[str] | None = None) -> int:
    harness = _guess_harness(argv)
    try:
        args = _args(argv)
        harness = args.harness
        allowed, reason, call = decide(harness, sys.stdin.read(), args.hook)
        if args.log:
            _log(args.log, allowed, reason, call)
    except BaseException as exc:
        allowed, reason = False, f"shim error: {type(exc).__name__}"
    return answer(harness, allowed, reason)


def _guess_harness(argv: list[str] | None) -> str:
    """So a bad command line still gets a deny in the right format."""
    raw = list(sys.argv[1:] if argv is None else argv)
    head = raw[: raw.index("--")] if "--" in raw else raw
    for name in ("agy", "pi"):
        if name in head or f"--harness={name}" in head:
            return name
    return "codex"


def _args(argv: list[str] | None) -> argparse.Namespace:
    raw = list(sys.argv[1:] if argv is None else argv)
    split = raw.index("--") if "--" in raw else len(raw)
    parser = argparse.ArgumentParser(prog="c5t-hook-shim")
    parser.add_argument("--harness", choices=("codex", "agy", "pi"), required=True)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args(raw[:split])
    args.hook = raw[split + 1 :]
    return args


def _log(path: Path, allowed: bool, reason: str, call: dict[str, Any]) -> None:
    line = {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "decision": "allow" if allowed else "deny",
        "reason": reason,
        "harness": call.get("harness"),
        "tool": call.get("tool"),
        "kind": call.get("kind"),
        "paths": call.get("paths"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(line) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
