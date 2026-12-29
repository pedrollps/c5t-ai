"""Put the bug bench on the path and give each test its own copy of FX-BUG."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

try:
    import c5t.verification.bugbench
except ImportError:  # staging: the bug bench is a sibling piece, not installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "bugbench" / "src"))
    import c5t.verification.bugbench


def _fx_bug() -> Path:
    """FX-BUG, wherever the layout puts the bug bench's fixtures (staging or the one repo)."""
    here = Path(c5t.verification.bugbench.__file__).resolve().parent
    for folder in (here, *here.parents):
        if (folder / "fixtures" / "FX-BUG").is_dir():
            return folder / "fixtures" / "FX-BUG"
    raise FileNotFoundError("FX-BUG")


FX_BUG = _fx_bug()


@pytest.fixture
def bench_root(tmp_path) -> Path:
    dest = tmp_path / "FX-BUG"
    shutil.copytree(FX_BUG, dest, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return dest


@pytest.fixture
def lock(bench_root) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256((bench_root / "criteria.toml").read_bytes()).hexdigest()
