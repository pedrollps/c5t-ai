"""Reads ``memory.toml``. Every tuning knob lives here, none in the code.

Example in ``tests/memory/memory.example.toml``. Paths are relative to the config file's folder.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from .glossary import Glossary


class ConfigError(ValueError):
    """The config file is unusable or asks for something that is off."""


@dataclass(frozen=True)
class MemoryConfig:
    """Settings for one store.

    not_found_cutoff: the best L3 hit must contain at least this share of the question's
    content words (after the glossary), or the answer is "not found". 0 turns the cut-off off.
    coverage_stem: compare words after stripping -s/-es/-ed/-ing for that share.
    """

    db: Path | None = None
    receipts: Path | None = None
    glossary: Glossary = field(default_factory=Glossary)
    glossary_path: Path | None = None
    not_found_cutoff: float = 0.5
    coverage_stem: bool = False
    top_k: int = 5
    l3_candidates: int = 50
    promote: bool = True
    l1_budget_tokens: int = 1200
    vector_enabled: bool = False

    def __post_init__(self) -> None:
        if not 0.0 <= self.not_found_cutoff <= 1.0:
            raise ConfigError("not_found_cutoff must be between 0 and 1")
        if self.top_k < 1 or self.l3_candidates < self.top_k:
            raise ConfigError("need 1 <= top_k <= l3_candidates")
        if self.l1_budget_tokens < 0:
            raise ConfigError("l1_budget_tokens must be 0 or more")
        if self.vector_enabled:
            raise ConfigError(
                "the vector layer stays off until Qwen3 embeddings and reranker are tested "
                "through llama.cpp and win on real questions"
            )


_SECTIONS = {
    "memory": {"db", "receipts", "glossary"},
    "lookup": {"not_found_cutoff", "coverage_stem", "top_k", "l3_candidates", "promote"},
    "context": {"l1_budget_tokens"},
    "vector": {"enabled", "backend", "base_url", "embed_model", "rerank_model"},
}


def load_config(path: str | Path) -> MemoryConfig:
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    _check_keys(data)
    base = path.parent
    mem = data.get("memory", {})
    look = data.get("lookup", {})
    glossary_path = _path(base, mem.get("glossary"))
    glossary = Glossary.from_toml(glossary_path) if glossary_path else Glossary()
    return MemoryConfig(
        db=_path(base, mem.get("db")),
        receipts=_path(base, mem.get("receipts")),
        glossary=glossary,
        glossary_path=glossary_path,
        not_found_cutoff=float(look.get("not_found_cutoff", 0.5)),
        coverage_stem=bool(look.get("coverage_stem", False)),
        top_k=int(look.get("top_k", 5)),
        l3_candidates=int(look.get("l3_candidates", 50)),
        promote=bool(look.get("promote", True)),
        l1_budget_tokens=int(data.get("context", {}).get("l1_budget_tokens", 1200)),
        vector_enabled=bool(data.get("vector", {}).get("enabled", False)),
    )


def _check_keys(data: dict[str, Any]) -> None:
    for section, value in data.items():
        if section not in _SECTIONS:
            raise ConfigError(f"unknown section [{section}]")
        if not isinstance(value, dict):
            raise ConfigError(f"[{section}] must be a table")
        unknown = set(cast(dict[str, Any], value)) - _SECTIONS[section]
        if unknown:
            raise ConfigError(f"unknown keys in [{section}]: {sorted(unknown)}")


def _path(base: Path, value: Any) -> Path | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ConfigError(f"path must be a string, got {value!r}")
    return (base / value).resolve()
