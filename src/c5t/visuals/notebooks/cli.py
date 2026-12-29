"""Command line: `c5t-notebooks list` names the notebooks; `c5t-notebooks open NAME` opens one."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PAGES = Path(__file__).resolve().parent / "pages"


def names() -> list[str]:
    return sorted(p.stem for p in PAGES.glob("*.py"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="c5t-notebooks", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    o = sub.add_parser("open")
    o.add_argument("name", choices=names())
    o.add_argument("--edit", action="store_true", help="open the notebook's code too")
    args = p.parse_args(sys.argv[1:] if argv is None else argv)
    if args.cmd == "list":
        print("\n".join(names()))
        return 0
    marimo = shutil.which("marimo")
    if not marimo:
        print("marimo is not installed", file=sys.stderr)
        return 2
    mode = "edit" if args.edit else "run"
    page = str(PAGES / f"{args.name}.py")
    return subprocess.run([marimo, mode, page], check=False).returncode  # noqa: S603
