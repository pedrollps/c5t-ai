"""Makes stable sha256 hashes of files, text and JSON, and tells if a locked file changed."""

from __future__ import annotations

from pathlib import Path

from c5t.core.hashing import canonical
from c5t.core.locked import sha256_file, tagged_bytes, tagged_text

sha256_bytes = tagged_bytes
sha256_text = tagged_text
canonical_json = canonical  # sorted keys, no spaces, UTF-8
__all__ = ["canonical_json", "lock_state", "sha256_bytes", "sha256_file", "sha256_text"]


def lock_state(path: Path, locks: dict[str, str], key: str) -> str:
    """``locked`` if the file's hash matches its lock, ``changed`` if not, ``unlocked``."""
    expected = locks.get(key)
    if expected is None:
        return "unlocked"
    return "locked" if sha256_file(path) == expected else "changed"
