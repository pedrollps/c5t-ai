"""The one versioned schema (``verifiers/receipt.v2.json``), checked by ``jsonschema``.

It covers the Verifier receipt (Annex A fields) and the other records that used to be checked
by hand: attestation, external judge config and test report, and the actor of a decision.
Any change to the file is a new version; a test pins its hash. Version 1 receipts already
stored in the database stay valid.

The hashed part of a receipt is ``verifier.Receipt.canonical()`` serialized by
``verifier.canonical_bytes``; ``receipt_sha256`` is the SHA-256 of those bytes.

``reproduce`` is run from the base tree root with ``<input_tree>`` replaced by the measured
tree (the staged tree of the intent); the placeholders keep the bytes stable.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

SCHEMA_PATH: Final[Path] = (
    Path(__file__).resolve().parents[1] / "verification/loop/verifiers/receipt.v2.json"
)
SCHEMA: Final[dict[str, Any]] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
SCHEMA_VERSION: Final[str] = "2"
ORIGINS: Final[tuple[str, ...]] = tuple(SCHEMA["$defs"]["origin"]["enum"])


def problems(kind: str, obj: object) -> list[str]:
    """Problems of ``obj`` against ``$defs/<kind>``; an empty list means valid."""
    from jsonschema import Draft202012Validator  # noqa: PLC0415 - 0.2 s the hook need not pay

    validator: Any = Draft202012Validator(SCHEMA | {"$ref": f"#/$defs/{kind}"})
    return sorted(f"{error.json_path}: {error.message}" for error in validator.iter_errors(obj))


def validate_receipt(obj: object) -> list[str]:
    return problems("receipt", obj)
