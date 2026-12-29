"""Stable judge entrypoint loaded from the base commit.

The launcher passes only JSON on stdin. This module derives the rest from the
base tree and writes the verdict through the normal intent path.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TextIO, cast

PROTOCOL = 1


def _response(status: str, detail: str, reason: str = "") -> dict[str, object]:
    return {
        "protocol": PROTOCOL,
        "status": status,
        "detail": detail,
        "reason": reason,
        "judge_source": "base",
    }


def _read_request(stdin: TextIO | None = None) -> dict[str, object]:
    raw = (stdin or sys.stdin).read()
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise TypeError("request must be an object")
    return cast(dict[str, object], parsed)


def _origin_ok(root: Path) -> bool:
    import c5t.verification.loop as c5t

    from . import intent as judge_intent

    base = root.resolve()
    for module in (c5t, judge_intent):
        file = getattr(module, "__file__", None)
        if not isinstance(file, str):
            return False
        try:
            Path(file).resolve().relative_to(base)
        except ValueError:
            return False
    return True


def main(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    out = stdout or sys.stdout
    try:
        request = _read_request(stdin)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(
            json.dumps(_response("invalid", f"invalid request: {exc}", "invalid_protocol")),
            file=out,
        )
        return 0
    if request.get("protocol") != PROTOCOL:
        print(
            json.dumps(_response("invalid", "unsupported judge protocol", "invalid_protocol")),
            file=out,
        )
        return 0
    root = (
        Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    )
    try:
        if not _origin_ok(root):
            print(
                json.dumps(
                    _response("invalid", "judge origin outside base", "origin_outside_tree")
                ),
                file=out,
            )
            return 0
        from .intent import judge_verify

        response = judge_verify(request)
    except Exception as exc:  # noqa: BLE001 - the launcher must receive a verdict
        response = _response("invalid", f"judge failed: {exc}", "judge_failed")
    print(json.dumps(response, sort_keys=True), file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
