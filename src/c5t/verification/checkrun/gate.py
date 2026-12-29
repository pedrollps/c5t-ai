"""The gate as a check: ``gate.repo`` runs the fast quality checks on a folder, one verdict.

Input ``{"root": "<repo folder>"}``. Steps, in order: lint (ruff), size and complexity (lizard:
50 lines, complexity 10), dead code (vulture, with each feature's whitelist), the file map
(every .py says its job, MAP.md current) and the machine rule (import-linter), each on the
folders that exist (src, scripts); then, for every Rust crate, format, lint, licenses and
advisories, unused dependencies (``gate_rust``). PASS when every step ran and passed; FAIL
naming the steps that failed; INDETERMINATE when a step's tool isn't installed. The judge runs
it before it judges any requirement, so nothing counts as met on a repo that fails its own
gate. The steps only read, so they run side by side (C5T_GATE_WORKERS=1 runs them one at a
time); the rows keep the order above. A step that already passed on the very same files and
tool is not run again (``gate_cache``; ``C5T_GATE_CACHE=0`` runs every step).

    python -m c5t.verification.checkrun.gate gate.repo --input gate.json
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from c5t.core import check_cli
from c5t.core.check_result import CheckResult, Status
from c5t.verification.checkrun import gate_cache, gate_rust

MAP_MODULE = "c5t.verification.gate.map"
RULE = "lint, size and complexity, dead code, file map, machine rule, Rust checks"


def _source_dirs(root: Path) -> list[str]:
    """The split staging tree has package-local src folders and tests beside them."""
    dirs = [d for d in ("src", "scripts") if (root / d).is_dir()]
    if not dirs and (root / "checkrun" / "src").is_dir():
        return ["."]
    return dirs


def steps(root: Path) -> list[tuple[str, list[str] | None]]:
    """(name, argv) per step; argv None when its tool isn't installed here."""
    dirs = _source_dirs(root)
    lists = sorted(
        str(p)
        for d in dirs
        for p in (root / d).rglob("vulture_whitelist.py")
        if "fixtures" not in p.parts
    )
    py = sys.executable

    def module(name: str, *args: str) -> list[str] | None:
        return [py, "-m", name, *args] if importlib.util.find_spec(name) else None

    linter = shutil.which("lint-imports", path=str(Path(py).parent)) or shutil.which("lint-imports")
    rows = [
        ("lint", module("ruff", "check", "--no-cache", *dirs)),
        (
            "size",
            module(
                "lizard", "-l", "python", "-L", "50", "-C", "10", "-w", *dirs, "-x", "*/fixtures/*"
            ),
        ),
        ("dead code", module("vulture", *dirs, *lists, "--exclude", "*/fixtures/*")),
        ("file map", module(MAP_MODULE, "check", str(root))),
    ]
    if _has_contracts(root):  # the machine rule applies where the repo declares it
        rows.append(("machine rule", [linter] if linter else None))
    return rows


def _has_contracts(root: Path) -> bool:
    pyproject = root / "pyproject.toml"
    declared = pyproject.is_file() and "[tool.importlinter]" in pyproject.read_text("utf-8")
    return declared or (root / ".importlinter").is_file()


def _run(argv: list[str], root: Path, env: dict[str, str] | None) -> dict[str, Any]:
    done = subprocess.run(  # noqa: S603 (fixed tools, argv, no shell)
        argv,
        cwd=root,
        env={**os.environ, **env} if env else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        check=False,
    )
    return {"exit": done.returncode, "tail": (done.stdout + done.stderr)[-600:]}


def _step(name: str, argv: list[str] | None, env, root: Path) -> dict[str, Any]:
    return {"step": name, **(_run(argv, root, env) if argv else {"exit": None, "tail": ""})}


SIZE_LIST_MAX = 200  # more changed files than this: measure the folders (Windows command length)


def _crate_hashes(root: Path) -> dict[str, str]:
    out = {}
    for manifest in gate_rust.crates(root):
        found = gate_cache.hashes(gate_cache.files(manifest.parent, root))
        out[manifest.parent.relative_to(root).as_posix()] = gate_cache.digest(found, root)
    return out


def _context(root: Path) -> dict[str, Any]:
    """What the cache needs: the Python steps' input hash, the .py files, each crate's hash."""
    dirs = _source_dirs(root)
    tree = [f for d in dirs for f in gate_cache.files(root / d, root)]
    tree += [root / n for n in gate_cache.ROOT_FILES if (root / n).is_file()]
    found = gate_cache.hashes(tree)
    py = {f: h for f, h in found.items() if f.suffix == ".py" and _not_fixture(f, root)}
    return {
        "cache": gate_cache.Cache(),
        "tree": gate_cache.digest(found, root),
        "py": py,
        "crates": _crate_hashes(root),
        "deny": gate_cache.hashes([gate_rust.DENY])[gate_rust.DENY],
        "advisories": gate_cache.advisories(gate_rust._advisories()),
    }


def _not_fixture(f: Path, root: Path) -> bool:
    return "fixtures" not in f.relative_to(root).parts


def _size_keys(opts: list[str], root: Path, py: dict[Path, str]) -> dict[Path, str]:
    rel = {f: f.relative_to(root).as_posix() for f in py}
    identity = gate_cache.command_identity(opts, root)
    return {f: gate_cache.keyed(identity, f"{rel[f]}:{h}") for f, h in py.items()}


def _size(argv: list[str], root: Path, ctx: dict[str, Any]) -> dict[str, Any]:
    """Lizard on the files that haven't passed yet as they are now (its limits are per file)."""
    cache, opts = ctx["cache"], argv[: argv.index("-w") + 1]
    keys = _size_keys(opts, root, ctx["py"])
    todo = [f for f, k in keys.items() if not cache.size_passed(k)]
    whole = len(todo) > SIZE_LIST_MAX
    if not todo:
        row = {"step": "size", "exit": 0, "tail": "", "cached": "every file"}
    else:
        run = argv if whole else [*opts, *(f.relative_to(root).as_posix() for f in todo)]
        row = _step("size", run, None, root) | {"measured": len(keys) if whole else len(todo)}
    if row["exit"] == 0:  # passes are kept; a file still in use is kept from being dropped
        for k in keys.values():
            cache.keep("size", k)
    return row


def _inputs(name: str, ctx: dict[str, Any]) -> str:
    """The hash of what a step reads; '' when it can't be known (then it always runs)."""
    if not name.startswith("rust "):
        return ctx["tree"]
    crate = ctx["crates"][name.rsplit(" ", 1)[1]]
    if not name.startswith("rust licenses"):
        return crate
    return f"{crate}:{ctx['deny']}:{ctx['advisories']}" if ctx["advisories"] else ""


def _cached(name: str, argv, env, root: Path, ctx: dict[str, Any]) -> dict[str, Any]:
    cache, inputs = ctx["cache"], _inputs(name, ctx)
    if not argv or not cache.on or not inputs:
        return _step(name, argv, env, root)
    if name == "size":
        return _size(argv, root, ctx)
    k = gate_cache.key(argv, root, inputs)
    when = cache.passed(k)
    if when:
        cache.keep("steps", k)  # still in use: kept from being dropped as old
        return {"step": name, "exit": 0, "tail": "", "cached": when}
    row = _step(name, argv, env, root)
    if row["exit"] == 0:
        cache.keep("steps", k)
    return row


def all_steps(root: Path) -> list[tuple[str, list[str] | None, dict[str, str] | None]]:
    """The Python steps, then each Rust crate's."""
    return [(name, argv, None) for name, argv in steps(root)] + gate_rust.steps(root)


def _workers() -> int:
    raw = os.environ.get("C5T_GATE_WORKERS", "")
    return int(raw) if raw.isdigit() and int(raw) > 0 else 8


def gate_repo(data: dict[str, Any], base: Path) -> CheckResult:
    root = Path(str(data.get("root", "")))
    root = root if root.is_absolute() else (base / root)
    if not root.is_dir():
        return CheckResult(None, "", Status.FAIL, {}, f"bad input: no folder {root}")
    gate_rust.refresh(root)
    ctx = _context(root)
    with ThreadPoolExecutor(max_workers=_workers()) as pool:
        rows = list(pool.map(lambda step: _cached(*step, root, ctx), all_steps(root)))
    ctx["cache"].save()
    failed = [r["step"] for r in rows if r["exit"] not in (0, None)]
    missing = [r["step"] for r in rows if r["exit"] is None]
    evidence = {"steps": rows, "root": str(root)}
    if failed:
        return CheckResult(len(failed), "steps", Status.FAIL, evidence, f"gate fails: {failed}")
    if missing:
        why = f"not run here (tool missing): {missing}"
        return CheckResult(len(missing), "steps", Status.INDETERMINATE, evidence, why)
    evidence["reference"] = {"kind": "gate", "rule": RULE}
    return CheckResult(0, "steps", Status.PASS, evidence, "every gate step passed")


CHECKS = {"gate.repo": gate_repo}


def main(argv: Sequence[str] | None = None) -> int:
    return check_cli.main(
        "c5t-gate", __doc__, CHECKS, lambda cid, data, base: CHECKS[cid](data, base), argv
    )


if __name__ == "__main__":
    raise SystemExit(main())
