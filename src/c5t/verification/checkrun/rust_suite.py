"""The Rust half of the full suite: every crate's tests, with line coverage next to Python's.

    python -m c5t.verification.checkrun.rust_suite [repo folder]

Runs ``cargo llvm-cov --summary-only --json`` per crate (``cargo test`` when cargo-llvm-cov is
not installed), each in its own cached target folder, and prints one line per crate: tests
passed or failed, lines covered. Exit 0 only when every crate's tests pass; 3 when cargo is
missing. Coverage counts Rust's own tests only: hook-rs and caps-rs are also driven from the
Python suite (parity and runaway tests), which this number doesn't see.

Speed: cargo-llvm-cov wipes its build folder on every run, so each crate was rebuilt from
scratch (about 4 s for the screens). Here only the old coverage counts (profraw files) are
wiped first (``cargo llvm-cov clean --profraw-only``), then the run keeps the build
(``--no-clean``): cargo still rebuilds whatever changed, and the coverage numbers are the same
as a clean run's (checked on all four crates, Dec 26).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from c5t.verification.checkrun import gate_rust


def _cache(root: Path, manifest: Path) -> str:
    return str(
        gate_rust.cache(root, manifest).with_name(gate_rust.cache(root, manifest).name + "-cov")
    )


def _cargo(argv: list[str], root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (cargo, fixed argv)
        argv,
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=1800,
        check=False,
    )


def one(root: Path, manifest: Path) -> dict:
    """Test one crate; its coverage when cargo-llvm-cov is there."""
    cargo, cov = gate_rust._tool("cargo"), gate_rust._tool("cargo-llvm-cov")
    path = ["--manifest-path", str(manifest)]
    env = {**os.environ, "CARGO_TARGET_DIR": _cache(root, manifest)}
    if cov:  # old counts out, build kept: same numbers as a clean run, no rebuild from scratch
        _cargo([cargo, "llvm-cov", "clean", "--profraw-only", *path], root, env)
    argv = [cargo, "test", *path]
    if cov:
        argv = [cargo, "llvm-cov", *path, "--summary-only", "--json", "--no-clean"]
    done = _cargo(argv, root, env)
    row = {
        "crate": manifest.parent.relative_to(root).as_posix(),
        "ok": done.returncode == 0,
        "lines": None,
        "tail": "" if done.returncode == 0 else done.stderr[-800:],
    }
    if cov and done.returncode == 0:
        lines = json.loads(done.stdout)["data"][0]["totals"]["lines"]
        row["lines"] = {
            "covered": lines["covered"],
            "count": lines["count"],
            "percent": round(lines["percent"], 1),
        }
    return row


def _line(r: dict) -> str:
    lines = r["lines"]
    cov = f"{lines['percent']}% of {lines['count']} lines" if lines else "no coverage"
    tail = f"\n{r['tail']}" if r["tail"] else ""
    return f"{'PASS' if r['ok'] else 'FAIL'}  {r['crate']}  ({cov}){tail}"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0] if args else ".").resolve()
    if not gate_rust._tool("cargo"):
        print("cargo is not installed: Rust tests not run", file=sys.stderr)
        return 3
    rows = [one(root, m) for m in gate_rust.crates(root)]
    for r in rows:
        print(_line(r))
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
