"""Stable hashes for model sources and parameter sets."""

from __future__ import annotations

from collections.abc import Mapping

from c5t.core.locked import sha256_file, strict_json, tagged_bytes

sha256_bytes = tagged_bytes
canonical_json = strict_json  # floats written by repr, so round-trip exact
__all__ = ["canonical_json", "params_hash", "sha256_bytes", "sha256_file"]


def params_hash(params: Mapping[str, float]) -> str:
    clean = {str(k): float(v) for k, v in params.items()}
    return sha256_bytes(canonical_json(clean).encode("utf-8"))
