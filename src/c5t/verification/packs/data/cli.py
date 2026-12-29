"""Command line: ``c5t-data-check <check_id> --input <file.json | ->``.

Prints the CheckResult as one JSON object on stdout and exits 0 whatever the
status. A usage problem (unknown check, unreadable or invalid JSON) exits 2.
Relative paths in the input are taken from the input file's folder (the current
folder for stdin) unless the input sets ``base_dir``.

The checks are imported only after the input is read, so a library missing at
import time (numpy, pandas) still gives a result: SKIPPED when the input says
``"optional": true``, otherwise FAIL ``tool_missing: <library>``. Never a traceback.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from c5t.core import check_cli
from c5t.verification.packs.data.result import CheckResult, Status

CHECK_IDS = ("data.hash", "data.limits", "data.residual", "data.schema")


def _run(check_id: str, data: dict, base: Path) -> CheckResult:
    try:
        from c5t.verification.packs.data.checks import CHECKS
    except ImportError as exc:
        status = Status.SKIPPED if data.get("optional") is True else Status.FAIL
        library = exc.name or "unknown"
        return CheckResult(None, "", status, {}, f"tool_missing: {library}")
    return CHECKS[check_id](data, base)


def main(argv: Sequence[str] | None = None) -> int:
    return check_cli.main("c5t-data-check", __doc__, CHECK_IDS, _run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
