"""N1: bare program names never resolve from the current directory (Windows plants)."""

from __future__ import annotations

import os
import shutil
import stat
import sys
from pathlib import Path

import pymupdf
import pytest

from c5t.verification.packs.paper import marker, verify


def _plant(directory: Path, name: str) -> Path:
    """An executable ``name`` in ``directory``: a python copy on Windows, a script elsewhere."""
    if os.name == "nt":
        target = directory / f"{name}.exe"
        shutil.copyfile(sys.executable, target)
    else:
        target = directory / name
        target.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        target.chmod(target.stat().st_mode | stat.S_IXUSR)
    return target


@pytest.fixture
def planted_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cwd = tmp_path / "agent-tree"
    cwd.mkdir()
    _plant(cwd, "git")
    _plant(cwd, "marker_single")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PATH", os.pathsep)  # only empty (relative) entries
    return cwd


def test_marker_bare_name_not_resolved_from_cwd(planted_cwd: Path, tmp_path: Path) -> None:
    document = pymupdf.open()
    document.new_page()
    pdf_file = tmp_path / "p.pdf"
    pdf_file.write_bytes(document.tobytes())
    document.close()
    with pytest.raises(marker.MarkerError, match="not found"):
        marker.run_marker(pdf_file, 1)


def test_git_bare_name_not_resolved_from_cwd(planted_cwd: Path) -> None:
    with pytest.raises(ValueError, match="not found"):
        verify._run_git(planted_cwd, "--version")


def test_absolute_path_entry_resolves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tool = _plant(bin_dir, "tool")
    monkeypatch.setenv("PATH", os.pathsep.join(["relative", str(bin_dir)]))
    found = marker.trusted_which("tool")
    assert found is not None
    assert Path(found).resolve() == tool.resolve()
