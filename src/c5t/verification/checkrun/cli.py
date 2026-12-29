"""Command line: ``c5t-check <check_id> --input <file.json | ->`` runs one check of any pack.

Prints one JSON object (value, unit, status, evidence, reason, tool_version) and exits as the
PC's c5t-check does: 0 PASS, 1 FAIL, 2 usage problem, 3 no verdict (INDETERMINATE or
SKIPPED). The verdict itself is the pack's own word, passed on unchanged; only tool_version is
added when the pack didn't give one. Words after the id (--input, --claim, ...) go to the pack.
An id no cloud pack owns goes to the PC packs' command, whose output and exit code are passed
on as they are.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Sequence

from c5t.verification.checkrun import table

EXIT = {"PASS": 0, "FAIL": 1}
NO_VERDICT = 3
USAGE = 2


def _version() -> str:
    from importlib import metadata  # here: 60 ms to load, needed only when the pack gave none

    for dist in ("c5t", "c5t-checkrun"):
        try:
            return f"{dist} {metadata.version(dist)}"
        except metadata.PackageNotFoundError:
            continue
    return "c5t (not installed)"


def _relay(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
    """Run the pack; its input comes from our stdin only when it was asked to read stdin."""
    data = sys.stdin.buffer.read() if "-" in cmd and sys.stdin is not None else b""
    return subprocess.run(cmd, input=data, capture_output=True, check=False)  # noqa: S603


def _fallback(check_id: str, rest: list[str]) -> int:
    module, _, func = table.FALLBACK.partition(":")
    try:
        found = importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        found = False
    if not found:
        print(f"unknown check {check_id!r}; known here: {table.known()}", file=sys.stderr)
        return USAGE
    code = (
        f"import sys; sys.argv = ['c5t-check'] + sys.argv[1:]; "
        f"from {module} import {func}; raise SystemExit({func}())"
    )
    done = _relay([sys.executable, "-c", code, check_id, *rest])
    sys.stdout.buffer.write(done.stdout)
    sys.stderr.buffer.write(done.stderr)
    return done.returncode


def _verdict(done: subprocess.CompletedProcess[bytes]) -> int:
    sys.stderr.buffer.write(done.stderr)
    if done.returncode != 0:
        return USAGE if done.returncode == USAGE else NO_VERDICT
    try:
        result = json.loads(done.stdout)
    except ValueError:
        result = None
    if not isinstance(result, dict) or "status" not in result:
        print("the pack printed no result", file=sys.stderr)
        return NO_VERDICT
    result.setdefault("tool_version", _version())
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False))
    return EXIT.get(str(result["status"]), NO_VERDICT)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else USAGE
    if args[0] == "--list":
        print("\n".join(table.known()))
        return 0
    check_id, rest = args[0], args[1:]
    found = table.command(check_id)
    if found is None:
        return _fallback(check_id, rest)
    module, before = found
    return _verdict(_relay([sys.executable, "-m", module, *before, check_id, *rest]))
