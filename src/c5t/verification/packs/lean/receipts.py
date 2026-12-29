"""Builds one receipt per claim in the receipt v2 shape (stand-in schema from the writing pack)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import toolchain
from .registry import Claim
from .result import Status

LAYER = "3"
METHOD = "Lean 4 + Mathlib proof, checked by the Lean kernel; axioms limited to 3"
LICENCE = "Apache-2.0 (Lean 4, Mathlib, LeanInteract)"


def tool_version(project: Path, lean_version: str, backend: str) -> str:
    return (
        f"{lean_version or 'lean unavailable'}; pin {toolchain.lean_pin(project)}; "
        f"mathlib {toolchain.mathlib_rev(project)}; backend {backend}"
    )


def reproduce(claim: Claim, backend: str) -> str:
    return f"c5t-lean-check lean.theorem --claim {claim.claim_id} --backend {backend}"


def build(
    claim: Claim,
    status: Status,
    hashes: dict[str, str],
    version: str,
    backend: str,
) -> dict[str, Any]:
    """Receipt fields Anexo A reads: claim, layer, method, tool, hashes, reproduce, origin."""
    limit = claim.limit or "holds for the real-number model in the locked statement only"
    return {
        "schema": "c5t.receipt.v2",
        "claim_id": claim.claim_id,
        "claim": claim.claim,
        "layer": LAYER,
        "method": METHOD,
        "verdict": status.value,
        "tool": {"name": "lean4+mathlib", "version": version, "licence": LICENCE},
        "hashes": hashes,
        "reproduce": reproduce(claim, backend),
        "origin": "DERIVED",
        "limit": limit,
    }
