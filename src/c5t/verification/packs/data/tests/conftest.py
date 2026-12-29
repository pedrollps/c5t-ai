"""Shared test helpers. Every test runs with the network blocked."""

from __future__ import annotations

import json
import shutil
import socket
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from c5t.verification.packs.data.dataset import TIME, DataSet

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "fx_data"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("network is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def fx(tmp_path: Path) -> Path:
    """A private copy of the frozen FX-DATA folder, safe to edit."""
    target = tmp_path / "fx_data"
    shutil.copytree(FIXTURE, target)
    return target


def load_input(folder: Path, name: str) -> dict[str, Any]:
    return json.loads((folder / name).read_text("utf-8"))


def make_dataset(
    times: np.ndarray, columns: dict[str, np.ndarray], units: dict[str, str], table: str = "T"
) -> DataSet:
    import pandas as pd  # loaded when a test builds a table, not when the suite collects

    frame = pd.DataFrame({TIME: times, **columns}).astype("float64")
    return DataSet({table: frame}, units, {}, "test")
