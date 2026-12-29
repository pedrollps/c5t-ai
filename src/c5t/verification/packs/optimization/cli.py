"""Command line: ``c5t-optimization-check <check_id> --input <file.json | ->``.

Prints the CheckResult as one JSON object on stdout and exits 0 whatever the
status. A usage problem (unknown check, unreadable or invalid JSON) exits 2.
For bit-exact repeats run it with OPENBLAS_NUM_THREADS=1, OMP_NUM_THREADS=1 and
PYTHONHASHSEED=0; the evidence records whether they were set.
"""

from __future__ import annotations

from collections.abc import Sequence

from c5t.core import check_cli
from c5t.verification.packs.optimization.checks import CHECKS


def main(argv: Sequence[str] | None = None) -> int:
    return check_cli.main(
        "c5t-optimization-check", __doc__, CHECKS, lambda cid, data, _base: CHECKS[cid](data), argv
    )


if __name__ == "__main__":
    raise SystemExit(main())
