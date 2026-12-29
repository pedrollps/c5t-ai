"""Evaluate STL formulas with rtamt. Runs inside the isolated ``.tools/rtamt`` venv.

Stdlib + rtamt only: it must not import ``c5t.verification.packs.common`` or
``c5t.verification.packs.control``.
Reads one JSON request on stdin, writes one JSON response on stdout.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import platform
import sys

SCHEMA_VERSION = 1


def _digest(request: dict) -> str:
    body = {k: v for k, v in request.items() if k != "input_sha256"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _evaluate(request: dict) -> dict:
    # rtamt's ANTLR runtime prints version warnings to stdout; keep stdout for the JSON.
    with contextlib.redirect_stdout(sys.stderr):
        from importlib.metadata import version

        import rtamt

        trace = request["trace"]
        n = len(trace["t"])
        signals = {name: [float(v) for v in trace[name]] for name in ("t", "y", "u")}
        results = []
        for item in request["specs"]:
            spec = rtamt.StlDiscreteTimeSpecification()
            for name in signals:
                spec.declare_var(name, "float")
            spec.declare_const("dt", "float", float(request["dt"]))
            for name, value in request["consts"].items():
                spec.declare_const(name, "float", float(value))
            spec.spec = item["formula"]
            spec.parse()
            rho = spec.evaluate({"time": list(range(n)), **signals})[0][1]
            results.append({"name": item["name"], "rho": float(rho)})
        tool_version = version("rtamt")
    return {
        "tool": "rtamt",
        "tool_version": tool_version,
        "python_version": platform.python_version(),
        "semantics": "discrete-time",
        "input_sha256": request["input_sha256"],
        "results": results,
    }


def main() -> int:
    request = json.load(sys.stdin)
    if request.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported schema_version")
    if request.get("input_sha256") != _digest(request):
        raise ValueError("input_sha256 mismatch")
    json.dump(_evaluate(request), sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
