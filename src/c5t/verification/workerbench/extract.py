"""Pull the unified diff out of a worker's answer: a ```diff block, or a bare diff."""

from __future__ import annotations

import re

FENCE = re.compile(r"```(?:diff|patch)?[ \t]*\n(.*?)```", re.DOTALL)
STARTS = ("diff --git", "--- ")


def diff_from(answer: str) -> str:
    """The first fenced block that looks like a diff, else the answer from its first diff line."""
    for block in FENCE.findall(answer):
        if any(line.startswith(STARTS) for line in block.splitlines()):
            return block if block.endswith("\n") else block + "\n"
    lines = answer.splitlines(keepends=True)
    for n, line in enumerate(lines):
        if line.startswith(STARTS):
            return "".join(lines[n:])
    return ""
