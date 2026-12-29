"""Compile the C sources with the host compiler and run the harness.

The compiler is the input's ``cc``, else the ``C5T_CC`` environment variable,
else the first of gcc, clang, cc found on PATH. Nothing is installed here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from c5t.verification.packs.firmware.hashing import file_sha256
from c5t.verification.packs.firmware.result import BuildError, RunError, ToolMissingError

BUNDLED_SOURCES = Path(__file__).parent / "c"
FILTER_FILES = ("rc_lpf_q15.c", "rc_lpf_q15.h", "rc_lpf_coef.h")
HARNESS_FILE = "harness.c"
WARNINGS = ("-Wall", "-Wextra", "-Wpedantic", "-Wconversion", "-Wsign-conversion", "-Werror")
BASE_FLAGS = ("-std=c11", "-O2", *WARNINGS)
UBSAN = ("-fsanitize=undefined", "-fno-sanitize-recover=all")
COMPILERS = ("gcc", "clang", "cc")


@dataclass(frozen=True)
class Toolchain:
    cc: str
    version: str
    flags: tuple[str, ...]


@dataclass(frozen=True)
class Built:
    exe: Path
    toolchain: Toolchain
    source_hashes: dict[str, str]


def find_compiler(requested: str | None) -> str:
    names = [requested] if requested else [os.environ.get("C5T_CC") or "", *COMPILERS]
    for name in filter(None, names):
        path = shutil.which(name)
        if path:
            return path
    raise ToolMissingError(f"no C compiler found (tried {', '.join(filter(None, names))})")


def compiler_version(cc: str) -> str:
    proc = subprocess.run(
        [cc, "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    lines = (proc.stdout or proc.stderr).splitlines()
    return lines[0].strip() if lines else "unknown"


def _compile(cc: str, flags: Sequence[str], sources: Sequence[Path], inc: Path, exe: Path):
    cmd = [cc, *flags, "-I", str(inc), *map(str, sources), "-o", str(exe)]
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
    )


def ubsan_works(cc: str, work: Path) -> bool:
    """True when this compiler can build and link with UBSan (MinGW gcc cannot)."""
    probe = work / "ubsan_probe.c"
    probe.write_text("int main(void) { return 0; }\n", encoding="utf-8", newline="\n")
    proc = _compile(cc, UBSAN, [probe], work, work / "ubsan_probe")
    return proc.returncode == 0


def source_dir(given: str | None, base: Path) -> Path:
    path = BUNDLED_SOURCES if not given else (base / given).resolve()
    missing = [f for f in (*FILTER_FILES, HARNESS_FILE) if not (path / f).is_file()]
    if missing:
        raise FileNotFoundError(f"missing C files in {path}: {missing}")
    return path


def build(src: Path, work: Path, cc_name: str | None, sanitize: str) -> Built:
    """Compile harness + filter into ``work``. ``sanitize`` is auto, on or off."""
    cc = find_compiler(cc_name)
    flags = BASE_FLAGS
    if sanitize == "on" or (sanitize == "auto" and ubsan_works(cc, work)):
        flags = (*BASE_FLAGS, *UBSAN)
    exe = work / ("harness.exe" if os.name == "nt" else "harness")
    proc = _compile(cc, flags, [src / HARNESS_FILE, src / "rc_lpf_q15.c"], src, exe)
    if proc.returncode != 0:
        raise BuildError(proc.stderr.strip()[-2000:] or f"exit code {proc.returncode}")
    hashes = {f: file_sha256(src / f) for f in (*FILTER_FILES, HARNESS_FILE)}
    return Built(exe, Toolchain(cc, compiler_version(cc), flags), hashes)


def _run(exe: Path, args: Sequence[str], stdin: str, timeout: float) -> list[int]:
    try:
        proc = subprocess.run(
            [str(exe), *args],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RunError(f"harness timed out after {timeout} s") from exc
    if proc.returncode != 0:
        tail = proc.stderr.strip()[-1000:]
        raise RunError(f"harness exit code {proc.returncode}: {tail}")
    try:
        return [int(tok) for tok in proc.stdout.split()]
    except ValueError as exc:
        raise RunError(f"harness printed something that is not an integer: {exc}") from exc


def read_coefficient(built: Built, timeout: float) -> int:
    out = _run(built.exe, ["--coef"], "", timeout)
    if len(out) != 1:
        raise RunError(f"--coef printed {len(out)} values, expected 1")
    return out[0]


def run_filter(built: Built, x: Sequence[int], y0: int, timeout: float) -> list[int]:
    stdin = " ".join(map(str, [y0, *x])) + "\n"
    out = _run(built.exe, [], stdin, timeout)
    if len(out) != len(x):
        raise RunError(f"harness returned {len(out)} samples for {len(x)} inputs")
    return out


def work_dir() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="c5t-firmware-")
