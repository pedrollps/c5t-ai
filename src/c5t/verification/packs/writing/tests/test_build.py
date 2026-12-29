"""Tests for build.py with fake engines, plus one real pdflatex build when it is installed."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.packs.writing.build import build_env, compile_pdf, engine_version
from c5t.verification.packs.writing.hashing import sha256_file
from c5t.verification.packs.writing.report import load_sources, render
from c5t.verification.packs.writing.result import BuildError, ToolMissingError
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import (
    FIXTURE,
    fake_tool,
    needs_pdflatex,
    write_style,
)


def engine_style(tmp_path: Path, script: Path, runs: int = 1, timeout: int = 120):
    path = write_style(
        tmp_path,
        "s.toml",
        {
            'argv = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", '
            '"-no-shell-escape", "{tex}"]': f'argv = ["{script.as_posix()}", "{{tex}}"]',
            "runs = 2": f"runs = {runs}",
            "timeout_s = 120": f"timeout_s = {timeout}",
        },
    )
    return load_style(path)


def test_fake_engine_writes_pdf(tmp_path: Path) -> None:
    script = fake_tool(
        tmp_path,
        "eng",
        (
            "if sys.argv[1] == '--version': print('fake 1.0'); sys.exit(0)\n"
            "tex = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')\n"
            "pathlib.Path(sys.argv[1]).with_suffix('.pdf').write_text("
            "os.environ['SOURCE_DATE_EPOCH'] + tex[:20])"
        ),
    )
    style = engine_style(tmp_path, script, runs=2)
    pdf = compile_pdf("\\documentclass{article}", style, tmp_path / "out")
    assert pdf.read_text("utf-8").startswith("1767225600")
    assert engine_version(style) == "fake 1.0"
    assert build_env(style)["FORCE_SOURCE_DATE"] == "1"


def test_engine_failures(tmp_path: Path) -> None:
    failing = engine_style(tmp_path, fake_tool(tmp_path, "bad", "print('! oops'); sys.exit(1)"))
    with pytest.raises(BuildError, match="exit 1: ! oops"):
        compile_pdf("x", failing, tmp_path / "a")
    silent = engine_style(tmp_path, fake_tool(tmp_path, "quiet", "sys.exit(0)"))
    with pytest.raises(BuildError, match="without a PDF"):
        compile_pdf("x", silent, tmp_path / "b")
    slow = engine_style(tmp_path, fake_tool(tmp_path, "slow", "time.sleep(5)"), timeout=1)
    with pytest.raises(BuildError, match="timed out"):
        compile_pdf("x", slow, tmp_path / "c")


def test_missing_engine(tmp_path: Path) -> None:
    style = engine_style(tmp_path, tmp_path / "no-such-engine")
    with pytest.raises(ToolMissingError):
        compile_pdf("x", style, tmp_path / "d")


@needs_pdflatex
def test_real_build_is_byte_stable(tmp_path: Path) -> None:
    style = load_style("builtin:standin")
    tex = render(load_sources(FIXTURE / "report.toml"), style)
    first = sha256_file(compile_pdf(tex, style, tmp_path / "one"))
    second = sha256_file(compile_pdf(tex, style, tmp_path / "two"))
    assert first == second
