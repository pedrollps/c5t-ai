"""The gate's Rust steps: format, lint, licenses and known advisories, unused dependencies.

One row per crate (every Cargo.toml under src, crates, visuals and tools, excluding fixtures and
target): ``cargo fmt --check``, ``cargo clippy --all-targets -D warnings``, ``cargo deny check``
(with ``deny.toml`` next to this file) and ``cargo machete``. Each crate builds into its own
cached target folder (C5T_CARGO_CACHE, else the user's cache folder), so a crate that did not
change costs cargo's own no-op check. The advisory database is fetched at most once an hour
(``refresh``, before the steps start); the licence steps then read it offline, side by side.
A tool that isn't installed gives that step "not run".
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

DENY = Path(__file__).with_name("deny.toml")
TOPS = ("src", "crates", "visuals", "tools")
FRESH_S = 3600  # advisories fetched less than an hour ago count as current


def crates(root: Path) -> list[Path]:
    found = (m for top in TOPS if (root / top).is_dir() for m in (root / top).rglob("Cargo.toml"))
    return sorted(m for m in found if not {"fixtures", "target"} & set(m.relative_to(root).parts))


def cache(root: Path, manifest: Path) -> Path:
    base = os.environ.get("C5T_CARGO_CACHE") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache"), "c5t", "cargo-target"
    )
    name = "-".join(manifest.parent.relative_to(root).parts)
    return Path(base) / name


def _tool(name: str) -> str | None:
    return shutil.which(name) or shutil.which(name, path=str(Path.home() / ".cargo" / "bin"))


def _advisories() -> Path:
    home = os.environ.get("CARGO_HOME") or str(Path.home() / ".cargo")
    return Path(home) / "advisory-dbs"


def _fresh() -> bool:
    dbs = [d for d in _advisories().glob("advisory-db-*") if d.is_dir()]
    return bool(dbs) and time.time() - max(d.stat().st_mtime for d in dbs) < FRESH_S


def refresh(root: Path) -> None:
    """Fetch the advisory database once when it is older than an hour (or missing)."""
    cargo, found = _tool("cargo"), crates(root)
    if not (cargo and _tool("cargo-deny") and found):
        return
    if _fresh():
        return
    done = subprocess.run(  # noqa: S603 (cargo deny fetch, fixed argv)
        [cargo, "deny", "--manifest-path", str(found[0]), "--config", str(DENY), "fetch"],
        capture_output=True,
        timeout=300,
        check=False,
    )
    if done.returncode == 0:  # a failed fetch (offline) leaves the old date, so it tries again
        for d in _advisories().glob("advisory-db-*"):
            os.utime(d)


def steps(root: Path) -> list[tuple[str, list[str] | None, dict[str, str] | None]]:
    """(name, argv or None when its tool is missing, extra environment) per crate and step."""
    cargo = _tool("cargo")
    have = {
        sub: bool(cargo and _tool(f"cargo-{sub}")) for sub in ("fmt", "clippy", "deny", "machete")
    }
    rows = []
    for manifest in crates(root):
        label = manifest.parent.relative_to(root).as_posix()
        env = {"CARGO_TARGET_DIR": str(cache(root, manifest))}
        path = ["--manifest-path", str(manifest)]
        commands = {
            "format": ("fmt", [cargo, "fmt", *path, "--check"]),
            "lint": ("clippy", [cargo, "clippy", *path, "--all-targets", "--", "-D", "warnings"]),
            "licenses": (
                "deny",
                [cargo, "deny", "--offline", *path, "--config", str(DENY), "check"],
            ),
            "unused deps": ("machete", [cargo, "machete", str(manifest.parent)]),
        }
        for step, (sub, argv) in commands.items():
            rows.append((f"rust {step} {label}", argv if have[sub] else None, env))
    return rows
