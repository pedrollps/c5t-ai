"""Shared test helpers: a copy of the proof project, a registry copy and a fake Lean backend."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from c5t.verification.packs.lean import backends, registry

PROJECT = registry.DEFAULT_PROJECT
REGISTRY = registry.DEFAULT_REGISTRY
ALLOWED_LINE = "'{name}' depends on axioms: [propext, Classical.choice, Quot.sound]"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A copy of the bundled Lake project (sources only) that a test may edit."""
    dest = tmp_path / "proofs"
    shutil.copytree(PROJECT, dest, ignore=shutil.ignore_patterns(".lake"))
    return dest


@pytest.fixture
def registry_copy(tmp_path: Path) -> Path:
    dest = tmp_path / "statements.toml"
    shutil.copy(REGISTRY, dest)
    return dest


def edit(path: Path, old: str, new: str) -> None:
    """Replace text that must appear exactly once (so a mutant edit never misses)."""
    text = path.read_text("utf-8")
    assert text.count(old) == 1, f"{old!r} appears {text.count(old)} times in {path.name}"
    path.write_text(text.replace(old, new), encoding="utf-8")


class FakeBackend:
    """Answers like Lean would: an axiom line for each ``#print axioms`` in the source."""

    name = "fake"

    def __init__(self, extra: str = "", line: str = ALLOWED_LINE, exc: Exception | None = None):
        self.extra, self.line, self.exc = extra, line, exc
        self.calls: list[str] = []

    def run(self, project: Path, source: str, timeout_s: float) -> backends.LeanRun:
        self.calls.append(source)
        if self.exc:
            raise self.exc
        names = re.findall(r"^#print axioms (\S+)$", source, re.MULTILINE)
        msgs = [backends.Message("info", self.line.format(name=n)) for n in names]
        if self.extra:
            severity, _, text = self.extra.partition(":")
            msgs.insert(0, backends.Message(severity, text))
        return backends.LeanRun(tuple(msgs), self.name, "Lean (version 4.37.0, fake)")


@pytest.fixture
def fake(monkeypatch):
    """Install a FakeBackend for every backend name; returns a setter for its behaviour."""

    def install(**kwargs) -> FakeBackend:
        fb = FakeBackend(**kwargs)
        monkeypatch.setattr(backends, "select", lambda name: fb)
        return fb

    return install
