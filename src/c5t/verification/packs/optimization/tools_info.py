"""Versions, licences and determinism facts recorded in every result's evidence."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from collections.abc import Mapping
from typing import Any

from c5t.verification.packs.optimization.result import ToolMissingError

LICENCES = {"cma": "BSD-3-Clause", "SALib": "MIT", "scipy": "BSD-3-Clause"}
DETERMINISM_ENV = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "PYTHONHASHSEED")
EXPECTED_ENV = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONHASHSEED": "0"}


def tool(dist: str) -> dict[str, str]:
    """Name, version and licence of an installed distribution."""
    try:
        version = importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError as exc:
        raise ToolMissingError(f"{dist} is not installed") from exc
    return {"name": dist, "version": version, "licence": LICENCES.get(dist, "unknown")}


def determinism() -> dict[str, Any]:
    env = {name: os.environ.get(name) for name in DETERMINISM_ENV}
    return {"env": env, "all_set": env == EXPECTED_ENV}


def input_hash(data: Mapping[str, Any]) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
