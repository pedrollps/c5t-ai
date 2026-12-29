"""SHA-256 of files and of JSON-able values, written ``sha256:<hex>`` as in the other packs."""

from __future__ import annotations

from typing import Any

from c5t.core.locked import sha256_file, strict_json, tagged_text

file_sha256 = sha256_file
__all__ = ["file_sha256", "value_sha256"]


def value_sha256(value: Any) -> str:
    return tagged_text(strict_json(value))
