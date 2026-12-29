"""Reads a unified diff: which files it touches, and a sha256 that ignores headers and spacing.

The sha256 matches the same change sent twice even if timestamps, index lines or trailing
spaces differ, so a failed diff sent again is caught before it runs.
"""

from __future__ import annotations

import hashlib
import re

_HEADER = re.compile(r"^(?:---|\+\+\+) (?:[ab]/)?(\S+)")
_SKIP = ("diff ", "index ", "new file mode", "deleted file mode", "similarity ", "rename ")


def touched(diff: str) -> list[str]:
    """Paths the diff changes, relative to the project root, in first-seen order."""
    seen: list[str] = []
    for line in diff.splitlines():
        match = _HEADER.match(line)
        if match and match.group(1) != "/dev/null" and match.group(1) not in seen:
            seen.append(match.group(1))
    return seen


def normalized(diff: str) -> str:
    """The change itself: file names from the headers, hunks, no timestamps or index lines."""
    out = []
    for line in diff.splitlines():
        if line.startswith(_SKIP):
            continue
        match = _HEADER.match(line)
        out.append(f"{line[:3]} {match.group(1)}" if match else line.rstrip())
    return "\n".join(out).strip() + "\n"


def sha256(diff: str) -> str:
    return "sha256:" + hashlib.sha256(normalized(diff).encode("utf-8")).hexdigest()
