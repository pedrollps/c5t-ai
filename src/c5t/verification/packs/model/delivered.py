"""A Modelica model delivered by a worker: its file, locked by sha256 before anything runs."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from c5t.verification.packs.model.hashing import sha256_file
from c5t.verification.packs.model.modelica_path import ModelicaModel
from c5t.verification.packs.model.result import ModelRunError


def delivered_model(name: str, spec: Mapping[str, Any]) -> ModelicaModel:
    """The class ``name`` from ``spec["file"]``, only if the file still has the locked hash.

    ``spec`` holds ``file``, ``sha256`` and ``outputs`` ({output name: unit}). The hash is
    taken when the worker hands the file over, so the judge never runs a file that changed
    after the claim was made.
    """
    for key in ("file", "sha256", "outputs"):
        if key not in spec:
            raise ValueError(f"modelica_file.{key} is required for a delivered model")
    file = Path(str(spec["file"]))
    if not file.is_file():
        raise ValueError(f"modelica_file.file not found: {file}")
    want = str(spec["sha256"]).removeprefix("sha256:").lower()
    got = sha256_file(file).removeprefix("sha256:").lower()
    if got != want:
        raise ModelRunError(f"delivered model changed: sha256 {got} is not the locked {want}")
    outputs = {str(k): str(v) for k, v in dict(spec["outputs"]).items()}
    if not outputs:
        raise ValueError("modelica_file.outputs must name at least one output")
    return ModelicaModel(name=name, file=file, outputs=outputs, param_units={}, defaults={})
