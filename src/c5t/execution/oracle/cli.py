"""Command line: `c5t-oracle tunnel | check | vm-files | key-line` for the Oracle VM model."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

from c5t.execution.oracle import probe, tunnel, vmfiles
from c5t.execution.oracle.settings import SettingsError, load


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-oracle", description=__doc__)
    p.add_argument("--config", type=Path, required=True, help="oracle.toml")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tunnel", help="open the tunnel and keep it up (or --print the ssh command)")
    t.add_argument("--print", action="store_true")
    sub.add_parser("check", help="check each service through the tunnel").add_argument("--service")
    v = sub.add_parser("vm-files", help="write the files to copy to the VM")
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--ctx", type=int, default=4096)
    v.add_argument("--threads", type=int, default=3)
    sub.add_parser("key-line", help="authorized_keys line for the tunnel-only key").add_argument(
        "public_key", type=Path
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        settings = load(args.config)
        if args.cmd == "tunnel":
            cmd = tunnel.argv(settings, tunnel.system_ssh())
            if args.print:
                print(shlex.join(cmd))
                return 0
            return tunnel.keep_up(cmd)
        if args.cmd == "check":
            services = [settings.service(args.service)] if args.service else settings.services
            results = [probe.probe(s) for s in services]
            print(json.dumps(results, indent=1))
            return 0
        if args.cmd == "vm-files":
            files = vmfiles.write(settings, args.out, args.ctx, args.threads)
            print(json.dumps([str(f) for f in files], indent=1))
            return 0
        print(vmfiles.key_line(settings, args.public_key.read_text("utf-8")), end="")
        return 0
    except (SettingsError, ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
