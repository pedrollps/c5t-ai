"""Read sched.toml: the reserve and the three models, with sizes measured on the PC."""

from __future__ import annotations

import tomllib
from pathlib import Path

from .budget import BYTES_PER_VALUE, Model

ROLES = ("resident", "worker", "embedder")
FIELDS = {
    "name",
    "file",
    "weights_mib",
    "layers",
    "kv_heads",
    "head_dim",
    "ctx",
    "cache",
    "compute_mib",
    "where",
}


class ConfigError(ValueError):
    """sched.toml is missing a part or has a wrong value."""


def load(path: str | Path) -> tuple[int, dict[str, Model]]:
    data = tomllib.loads(Path(path).read_text("utf-8"))
    reserve = data.get("gpu", {}).get("reserve_mib")
    if not isinstance(reserve, int):
        raise ConfigError("[gpu] reserve_mib: measure nvidia-smi's used MiB before any model")
    return reserve, {role: _model(data, role) for role in ROLES}


def _model(data: dict, role: str) -> Model:
    table = data.get(role)
    if not isinstance(table, dict):
        raise ConfigError(f"missing [{role}]")
    unknown = set(table) - FIELDS
    if unknown:
        raise ConfigError(f"[{role}] unknown keys: {sorted(unknown)}")
    if table.get("cache", "q8_0") not in BYTES_PER_VALUE:
        raise ConfigError(f"[{role}] cache must be one of {sorted(BYTES_PER_VALUE)}")
    try:
        return Model(**table)
    except TypeError as exc:
        raise ConfigError(f"[{role}] {exc}") from exc
