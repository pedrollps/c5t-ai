"""SHA-256 of bytes, files and text for the lean pack, ``sha256:<hex>``, from the shared core."""

from __future__ import annotations

from c5t.core.locked import sha256_file, tagged_bytes, tagged_text

bytes_sha256 = tagged_bytes
text_sha256 = tagged_text
file_sha256 = sha256_file
__all__ = ["bytes_sha256", "file_sha256", "text_sha256"]
