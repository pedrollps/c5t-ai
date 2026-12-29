"""Tests for slicing functions, classes and methods out of a Python file."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.memory.store.symbols import slice_symbols

SOURCE = '''"""Ratio control."""

import math


@staticmethod
def kp_limit(x):
    return min(x, 2.5)


class Ratio:
    def step(self, u):
        return math.tanh(u)

    async def run(self):
        pass
'''


def test_slices_with_decorators_and_methods(tmp_path: Path) -> None:
    path = tmp_path / "ratio.py"
    path.write_text(SOURCE)
    found, missing = slice_symbols(path, ["kp_limit", "Ratio.step", "Ratio.run", "nope"], "r.py")
    by = {s.name: s for s in found}
    assert by["kp_limit"].text.startswith("@staticmethod") and by["kp_limit"].start == 6
    assert "math.tanh" in by["Ratio.step"].text and "pass" not in by["Ratio.step"].text
    assert by["Ratio.run"].file == "r.py"
    assert missing == ["nope"]
    assert slice_symbols(path, ["kp_limit.x"])[1] == ["kp_limit.x"]


def test_bad_python_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.py"
    path.write_text("def (:\n")
    with pytest.raises(SyntaxError):
        slice_symbols(path, ["x"])
