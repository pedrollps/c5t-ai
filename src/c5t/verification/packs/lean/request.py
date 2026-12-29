"""Reads and validates a check's JSON input into a Request (claims, project, backend, limits)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import registry
from .backends import BACKENDS
from .result import BadInputError

DEFAULT_TIMEOUT_S = 1800.0


@dataclass(frozen=True)
class Request:
    claims: tuple[registry.Claim, ...]
    registry_path: Path
    project: Path
    backend: str
    timeout_s: float
    optional: bool


def _path(data: Mapping[str, Any], key: str, base: Path, default: Path) -> Path:
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or not value:
        raise BadInputError(f"{key} must be a path")
    return (Path(base) / value).resolve()


def _claims(data: Mapping[str, Any], known: dict[str, registry.Claim]) -> tuple:
    ids = data.get("claims")
    if ids is None:
        return tuple(known.values())
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise BadInputError("claims must be a non-empty list of claim ids")
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise BadInputError(f"unknown claim ids: {unknown}")
    return tuple(known[i] for i in dict.fromkeys(ids))


def _timeout(data: Mapping[str, Any]) -> float:
    value = data.get("timeout_s", DEFAULT_TIMEOUT_S)
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        raise BadInputError("timeout_s must be a positive number")
    return float(value)


def parse(data: Mapping[str, Any], base: Path) -> Request:
    """Build a Request; paths are relative to ``base`` (the input file's folder)."""
    reg_path = _path(data, "registry", base, registry.DEFAULT_REGISTRY)
    project = _path(data, "project", base, registry.DEFAULT_PROJECT)
    if not project.is_dir():
        raise BadInputError(f"project folder not found: {project}")
    backend = data.get("backend", "auto")
    if backend not in BACKENDS:
        raise BadInputError(f"backend must be one of {BACKENDS}")
    optional = data.get("optional", False)
    if not isinstance(optional, bool):
        raise BadInputError("optional must be true or false")
    claims = _claims(data, registry.load(reg_path))
    return Request(claims, reg_path, project, backend, _timeout(data), optional)
