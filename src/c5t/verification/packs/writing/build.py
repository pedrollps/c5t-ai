"""Compiles a rendered .tex into a PDF with the style's engine, fixed date and fixed PDF ID."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from c5t.core.process import capture_tool
from c5t.verification.packs.writing.result import BuildError, ToolMissingError
from c5t.verification.packs.writing.style import Style


def engine_path(style: Style) -> str:
    exe = shutil.which(style.engine().argv[0])
    if exe is None:
        raise ToolMissingError(style.engine().argv[0])
    return exe


def engine_version(style: Style) -> str:
    """First line of ``<engine> --version``, for the evidence."""
    proc = capture_tool(
        [engine_path(style), "--version"],
        timeout=30,
    )
    lines = (proc.stdout or proc.stderr).splitlines()
    return lines[0].strip() if lines else "unknown"


def build_env(style: Style) -> dict[str, str]:
    """Same clock for every build: SOURCE_DATE_EPOCH and FORCE_SOURCE_DATE, UTC."""
    env = dict(os.environ)
    env.update(
        {
            "SOURCE_DATE_EPOCH": str(style.build.source_date_epoch),
            "FORCE_SOURCE_DATE": "1",
            "TZ": "UTC",
        }
    )
    return env


def compile_pdf(tex: str, style: Style, workdir: Path, name: str = "report") -> Path:
    """Write ``name.tex`` in ``workdir``, run the engine ``runs`` times, return the PDF."""
    engine = style.engine()
    exe = engine_path(style)
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / f"{name}.tex").write_text(tex, encoding="utf-8", newline="\n")
    argv = [exe] + [a.replace("{tex}", f"{name}.tex") for a in engine.argv[1:]]
    for _ in range(engine.runs):
        try:
            proc = capture_tool(
                argv,
                cwd=workdir,
                env=build_env(style),
                timeout=style.build.timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise BuildError(f"engine timed out after {style.build.timeout_s} s") from exc
        if proc.returncode != 0:
            tail = " | ".join((proc.stdout + proc.stderr).strip().splitlines()[-6:])
            raise BuildError(f"engine exit {proc.returncode}: {tail}")
    pdf = workdir / f"{name}.pdf"
    if not pdf.is_file():
        raise BuildError("engine finished without a PDF")
    return pdf
