"""tools/branch_check.sh fails closed: an error never turns into a smaller test run."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from c5t.core.process import run_tool

ROOT = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")


@pytest.mark.skipif(BASH is None, reason="bash is not on PATH")
def test_unknown_base_ref_stops_before_any_test_runs() -> None:
    result = run_tool(
        [str(BASH), "tools/branch_check.sh", "no-such-ref-0f3a9c"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 2
    assert "git diff against no-such-ref-0f3a9c failed" in result.stderr
    assert "gate exit" not in result.stdout
