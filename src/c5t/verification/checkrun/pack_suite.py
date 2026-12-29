"""Gate the unified tree first, then run independent pytest packs in bounded parallel processes."""

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

from c5t.verification.checkrun.same_results import differences, gate_run, outcomes


def packs():
    """Discover Python test directories in this checkout, excluding nested Rust fixtures."""
    return sorted(
        {
            p.parent
            for p in Path("src/c5t").rglob("tests/test_*.py")
            if not {"fixtures", "rs", "target"} & set(p.parts)
        }
    )


def run_pack(folder: Path, dest: Path):
    pack = ".".join(folder.parts[2:-1])
    report = dest / f"{pack}.xml"
    env = dict(os.environ, COVERAGE_FILE=str(dest / f".coverage-{pack}"))
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-q",
        "-rs",
        f"--junitxml={report}",
        str(folder),
    ]
    with (dest / f"{pack}.log").open("wb") as log:
        proc = subprocess.run(  # noqa: S603 (fixed command and pack names)
            cmd,
            cwd=Path.cwd(),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    tests = outcomes(report) if report.exists() else {}
    return proc.returncode == 0 and bool(tests), {f"{pack}/{k}": v for k, v in tests.items()}


def _compare(path, results):
    return differences(json.loads(path.read_text("utf-8")), results) if path else []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    dest = args.out.resolve()
    if dest.is_relative_to(Path.cwd()):
        parser.error("use a fresh output directory outside staging")
    dest.mkdir(parents=True)
    start = monotonic()
    gate = gate_run(Path.cwd(), {})
    split = monotonic()
    (dest / "gate.json").write_text(json.dumps(gate), "utf-8")
    if gate["status"] != "PASS":
        print(gate)
        return 1
    folders = packs()
    if not folders:
        parser.error("no test packs found in src/c5t")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(lambda p: run_pack(p, dest), folders))
    results = {k: v for _, tests in rows for k, v in tests.items()}
    (dest / "tests.json").write_text(json.dumps(results, sort_keys=True), "utf-8")
    diff = _compare(args.compare, results)
    stats = {
        "workers": args.workers,
        "gate_s": split - start,
        "suite_s": monotonic() - split,
        "tests": len(results),
        "differences": diff if args.compare else None,
        "success": all(ok for ok, _ in rows) and not diff,
    }
    (dest / "summary.json").write_text(json.dumps(stats), "utf-8")
    print(json.dumps(stats))
    return 0 if stats["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
