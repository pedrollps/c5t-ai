"""sha256 of files, of a mesh's points and triangles, and of the solver setup."""

from __future__ import annotations

import hashlib
import json
from importlib import metadata
from pathlib import Path
from typing import Any

from .meshes import _np

LINEAR_SOLVER = "skfem.solve (scipy.sparse.linalg.spsolve)"


def sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def mesh_sha256(mesh: Any) -> str:
    """Points as little-endian float64 and triangles as little-endian int64, in that order."""
    np = _np()
    digest = hashlib.sha256()
    digest.update(np.ascontiguousarray(mesh.p, dtype="<f8").tobytes())
    digest.update(np.ascontiguousarray(mesh.t, dtype="<i8").tobytes())
    return "sha256:" + digest.hexdigest()


def _version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "unknown"


def solver_setup(element: str) -> dict[str, str]:
    """What solved it: library versions, element and linear solver."""
    return {
        "scikit-fem": _version("scikit-fem"),
        "numpy": _version("numpy"),
        "scipy": _version("scipy"),
        "element": element,
        "linear_solver": LINEAR_SOLVER,
    }


def solver_sha256(setup: dict[str, str]) -> str:
    text = json.dumps(setup, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()
