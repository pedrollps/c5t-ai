"""Helpers for the stress tests: fake tools and a short way to build a Case."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from c5t.verification.stress.cases import Case
from c5t.verification.stress.verdict import Status


@pytest.fixture
def tool(tmp_path):
    """Write a Python fake tool into tmp_path and return its path."""

    def _make(name: str, body: str) -> Path:
        path = tmp_path / f"{name}.py"
        path.write_text(textwrap.dedent(body), encoding="utf-8")
        return path

    return _make


def case(cmd, expect=("FAIL",), stage="known_bad", **kw) -> Case:
    """A Case with defaults suited to tests."""
    return Case(
        id=kw.pop("id", "t.case"),
        stage=stage,
        cmd=tuple(str(c) for c in cmd),
        expect=frozenset(Status(e) for e in expect),
        timeout_s=kw.pop("timeout_s", 20),
        **kw,
    )
