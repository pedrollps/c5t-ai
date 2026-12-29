"""Shared test helpers: the FX-RC input, a compiler marker and source mutation."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from c5t.verification.packs.firmware.build import BUNDLED_SOURCES, COMPILERS

HAS_CC = any(shutil.which(c) for c in COMPILERS)
needs_cc = pytest.mark.skipif(not HAS_CC, reason="no host C compiler (gcc, clang, cc)")

FX_RC = {"design": {"tau": 1.0, "dt": 0.01}, "reference": {"name": "FX-RC"}}


def fx_input(**extra) -> dict:
    return {**FX_RC, **extra}


def copy_sources(dest: Path) -> Path:
    out = dest / "c"
    shutil.copytree(BUNDLED_SOURCES, out)
    return out


def mutate(dest: Path, filename: str, replacements: list[tuple[str, str]]) -> Path:
    """Copy the bundled C into ``dest`` and apply text replacements to one file.

    Every ``old`` must appear exactly once, so a mutant can never silently be the
    original code.
    """
    src = copy_sources(dest)
    path = src / filename
    text = path.read_text("utf-8")
    for old, new in replacements:
        assert text.count(old) == 1, f"mutation target not found once: {old!r}"
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return src
