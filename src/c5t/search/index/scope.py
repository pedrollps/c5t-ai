"""Decide which files may enter an index: secrets, keys and barred folders never do."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import PurePath

DENY_NAMES = (
    ".env",
    ".env.*",
    "*.env",
    "*.key",
    "*.pem",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "id_ecdsa*",
    "*.kdbx",
    "OpenCode.txt",
    "credentials.json",
    "credentials.toml",
    "secrets.*",
    ".netrc",
    ".pgpass",
    "*.ovpn",
    ".git-credentials",
)
DENY_DIRS = (".ssh", ".gnupg", "c5t-decoy", ".aws", ".azure", ".docker")
SKIP_DIRS = (
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "target",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".c5t-index",
    ".tox",
    "dist",
    "build",
)


@dataclass(frozen=True)
class Scope:
    """Glob rules on names and relative paths; deny wins over everything."""

    deny: tuple[str, ...] = field(default_factory=tuple)

    def denied(self, rel: str) -> str | None:
        """The rule that bars rel (a path relative to its root, '/' separated), or None."""
        parts = PurePath(rel).parts
        for part in parts[:-1]:
            if part in DENY_DIRS:
                return f"barred folder {part}"
        name = parts[-1] if parts else rel
        for pattern in DENY_NAMES:
            if fnmatch.fnmatch(name, pattern):
                return f"secret file pattern {pattern}"
        for pattern in self.deny:
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(name, pattern):
                return f"config deny {pattern}"
        return None

    def skip_dir(self, name: str) -> bool:
        """True for folders that are walked past: tool caches and barred folders."""
        return name in SKIP_DIRS or name in DENY_DIRS
