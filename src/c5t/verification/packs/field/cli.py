"""Command line: `c5t-field-check field.fem --input <file.json | ->` prints one CheckResult as JSON.

Exits 0 whatever the status; an unknown check or unreadable JSON exits 2. Relative paths in the
input are taken from the input file's folder (the current folder for stdin).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from c5t.core import check_cli

CHECK_IDS = ("field.ccx_beam", "field.fem")


def _run(check_id: str, data: dict, base: Path) -> object:
    from .checks import CHECKS  # late: a missing solver still gives usage errors first

    return CHECKS[check_id](data, base)


def main(argv: Sequence[str] | None = None) -> int:
    return check_cli.main("c5t-field-check", __doc__, CHECK_IDS, _run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
