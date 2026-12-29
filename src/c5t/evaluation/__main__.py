"""Provide PC readiness, rehearsal, live trial and masked scoring commands."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from time import monotonic

from .campaign import campaign, finalize
from .machines import Machines
from .manual import demo


def doctor():
    import numpy
    import scipy

    status = Machines(Path.cwd(), "default", monotonic() + 30).call(
        "execution.harness", "check", "codex", "--workdir", Path.cwd()
    )
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    writable = os.access(home if home.exists() else home.parent, os.W_OK)
    print(
        json.dumps(
            dict(
                python=sys.version,
                numpy=numpy.__version__,
                scipy=scipy.__version__,
                git=shutil.which("git"),
                codex=status,
                codex_home_writable=writable,
            ),
            indent=2,
        )
    )
    return 0 if writable and status["signed_in"] and shutil.which("git") else 1


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(required=True, dest="mode")
    sub.add_parser("doctor")
    for mode in ("rehearse", "live", "finalize", "demo"):
        p = sub.add_parser(mode)
        p.add_argument("folder", type=Path)
        if mode == "live":
            p.add_argument("--pairs", type=int, default=3, choices=range(1, 16))
            p.add_argument("--model", required=True)
        if mode == "finalize":
            p.add_argument("checksum")
            p.add_argument("ratings", type=Path)
    args = parser.parse_args()
    if args.mode == "demo":
        return demo(args.folder)
    if args.mode == "doctor":
        return doctor()
    if args.mode == "finalize":
        print(
            json.dumps(
                finalize(args.folder, args.checksum, json.loads(args.ratings.read_bytes())),
                indent=2,
            )
        )
        return 0
    ok, key = campaign(
        args.folder,
        getattr(args, "model", "scripted"),
        getattr(args, "pairs", 1),
        4500,
        args.mode == "rehearse",
    )
    print(json.dumps(dict(completed=ok, manifest_sha256=key)))
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
