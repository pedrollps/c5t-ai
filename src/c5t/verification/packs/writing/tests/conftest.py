"""Shared test helpers: network blocked, a private copy of FX-WRITE, fake outside tools."""

from __future__ import annotations

import json
import os
import shutil
import socket
from pathlib import Path
from typing import Any

import pytest

from c5t.verification.packs.writing.checks import run_check
from c5t.verification.packs.writing.hashing import sha256_file
from c5t.verification.packs.writing.inputs import CheckInput
from c5t.verification.packs.writing.result import CheckResult
from c5t.verification.packs.writing.style import builtin_style_path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "fx_write"
HAS_PDFLATEX = shutil.which("pdflatex") is not None
HAS_VALE = shutil.which("vale") is not None
needs_pdflatex = pytest.mark.skipif(not HAS_PDFLATEX, reason="pdflatex not on PATH")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("network is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def fx(tmp_path: Path) -> Path:
    """A private copy of the frozen FX-WRITE folder, safe to edit."""
    target = tmp_path / "fx_write"
    shutil.copytree(FIXTURE, target)
    return target


def load_input(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def check(check_id: str, input_path: Path, **override: Any) -> CheckResult:
    data = {**load_input(input_path), **override}
    return run_check(check_id, CheckInput(data, input_path.parent))


def locked_style(input_path: Path, style: Path) -> dict[str, Any]:
    """Input overrides that use ``style`` and lock it, so a PASS has a locked reference."""
    key = Path(os.path.relpath(style.resolve(), input_path.parent.resolve())).as_posix()
    locks = {**load_input(input_path).get("locks", {}), key: sha256_file(style)}
    return {"style": str(style), "locks": locks}


def standin_text() -> str:
    return builtin_style_path("standin").read_text("utf-8")


def write_style(folder: Path, name: str, replacements: dict[str, str]) -> Path:
    """A copy of the stand-in style with some lines replaced."""
    text = standin_text()
    for old, new in replacements.items():
        assert old in text, old
        text = text.replace(old, new)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def fake_tool(folder: Path, name: str, body: str) -> Path:
    """A small Python script standing in for an outside program."""
    from c5t.core.tests.fixture_tools import python_tool

    return python_tool(folder / name, f"import sys, os, json, time, pathlib\n{body}\n")
