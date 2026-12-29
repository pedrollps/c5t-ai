"""Command line: ``c5t-control-check <check_id> --input <file.json | ->`` (runner shared in core).

Prints the CheckResult as one JSON object on stdout and exits 0 whatever the
status. A usage problem (unknown check, unreadable or invalid JSON) exits 2.
Paths in the input are relative to the input file's folder (stdin: the current
folder).
"""

from __future__ import annotations

from collections.abc import Sequence

from c5t.core import check_cli
from c5t.verification.packs.control.options.checks import CHECKS


def main(argv: Sequence[str] | None = None) -> int:
    return check_cli.main(
        "c5t-control-check", __doc__, CHECKS, lambda cid, data, base: CHECKS[cid](data, base), argv
    )


if __name__ == "__main__":
    raise SystemExit(main())
