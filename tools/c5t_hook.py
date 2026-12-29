"""C5T hook wrapper core, copied into the fixed bin by tools/install_hook_bin.py.

Run only as `<bin>/runtime/python -I -S -B <bin>/c5t_hook.py <MANIFEST_SHA256> <mode> ...`
by the generated c5t-hook.(sh|cmd), which carry the pinned manifest hash. Stdlib only:
nothing from lib/ is imported before MANIFEST.sha256 matches the pin and every file in lib/
(and this file) matches MANIFEST. Any failure exits 2.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

MANIFEST = "MANIFEST.sha256"
SELF = "c5t_hook.py"
MODES = {"hook": ("claude", "opencode", "hermes"), "staged": ()}


class HookBinError(Exception):
    pass


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _location(argv0: str, declared: str) -> Path:
    script = Path(argv0)
    if not script.is_absolute():
        raise HookBinError(f"wrapper path is relative: {argv0}")
    home = script.parent
    expected = Path(declared)
    if not expected.is_absolute() or not _same(home, expected):
        raise HookBinError(f"wrapper outside the fixed bin: {home} (declared {expected})")
    if os.name != "nt" and str(home).startswith("/mnt/"):
        raise HookBinError("bin under /mnt is not allowed")
    runtime = Path(os.path.abspath(sys.executable))
    if not runtime.is_relative_to(Path(os.path.abspath(home / "runtime"))):
        raise HookBinError(f"interpreter outside the bin runtime: {sys.executable}")
    return home


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


EXCLUDED = {MANIFEST, "c5t-hook.sh", "c5t-hook.cmd"}


def _bin_files(home: Path) -> set[str]:
    found: set[str] = set()
    for root, dirs, files in os.walk(home):
        for name in dirs + files:
            if _is_link(Path(root) / name):
                raise HookBinError(f"link inside the bin: {Path(root) / name}")
        for name in files:
            rel = (Path(root) / name).relative_to(home).as_posix()
            if rel not in EXCLUDED:
                found.add(rel)
    return found


def _parse(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or not lines[0].startswith("commit ") or len(lines[0]) != 47:
        raise HookBinError("manifest without commit header")
    entries: dict[str, str] = {}
    for line in lines[1:]:
        if line.startswith(("base ", "python ")):
            continue
        digest, sep, rel = line.partition("  ")
        if not sep or len(digest) != 64 or not rel or rel in entries:
            raise HookBinError(f"malformed manifest line: {line!r}")
        entries[rel] = digest
    if list(entries) != sorted(entries):
        raise HookBinError("manifest is not sorted")
    return entries


def verify(home: Path, pin: str) -> None:
    raw = (home / MANIFEST).read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin:
        raise HookBinError("MANIFEST hash differs from the pinned hash")
    entries = _parse(raw.decode("utf-8"))
    if SELF not in entries:
        raise HookBinError("wrapper missing from MANIFEST")
    listed = set(entries)
    actual = _bin_files(home)
    if listed != actual:
        extra, missing = sorted(actual - listed), sorted(listed - actual)
        raise HookBinError(f"bin differs from MANIFEST (extra={extra}, missing={missing})")
    for rel, digest in entries.items():
        if _sha(home / rel) != digest:
            raise HookBinError(f"hash mismatch: {rel}")


def _argv(mode: str, rest: list[str]) -> list[str]:
    from c5t.core.process import run_tool

    top = run_tool(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
    ).stdout.strip()
    if mode == "hook" and len(rest) == 1 and rest[0] in MODES["hook"]:
        return ["intent", "hook", "--tool", rest[0], "--repo", top]
    if mode == "staged" and not rest:
        return ["intent", "check", "--staged", "--repo", top]
    raise HookBinError(f"unsupported wrapper arguments: {[mode, *rest]}")


def run(argv: list[str]) -> int:
    if len(argv) < 4 or argv[3] not in MODES:  # staged mode has no 5th argument
        raise HookBinError("usage: c5t_hook.py <pin> <bin> hook <tool> | <pin> <bin> staged")
    home = _location(argv[0], argv[2])
    verify(home, argv[1])
    lib = home / "lib"
    sys.path[:0] = [str(lib / "src"), str(lib)]
    import c5t.verification.loop as c5t  # noqa: PLC0415 - only after the manifest check
    from c5t.verification.loop.cli import main  # noqa: PLC0415

    if not _same(Path(str(c5t.__file__)).parent, lib / "src/c5t/verification/loop"):
        raise HookBinError(f"c5t imported from outside lib: {c5t.__file__}")
    return main(_argv(argv[3], argv[4:]))


def entry(argv: list[str]) -> int:
    try:
        code = run(argv)
    except SystemExit as exc:
        code = exc.code
    except BaseException as exc:  # noqa: BLE001 - every failure must block
        print(f"BLOCKED by C5T: hook bin: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0 if code == 0 else 2


if __name__ == "__main__":
    sys.exit(entry(sys.argv))
