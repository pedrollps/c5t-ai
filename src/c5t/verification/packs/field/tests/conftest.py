"""Shared test helpers: copy the FX-FIELD fixtures to a temp folder and write a locked input."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "fx_field"


def sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def fx(tmp_path: Path) -> Path:
    shutil.copytree(FIXTURES, tmp_path / "fx")
    return tmp_path / "fx"


def make_input(folder: Path, case: str, model: str, *, lock: bool = True) -> dict:
    data: dict = {
        "case": f"{case}.toml",
        "model": model,
        "criteria": "criteria.toml",
        "optional": False,
        "locks": {},
    }
    if lock:
        data["locks"] = {
            f"{case}.toml": sha(folder / f"{case}.toml"),
            "criteria.toml": sha(folder / "criteria.toml"),
        }
    return data


def write_input(folder: Path, data: dict) -> Path:
    path = folder / "input.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path
