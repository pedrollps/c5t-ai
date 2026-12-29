"""Which worktree paths an agent must never change, and a matcher for them.

BASE is the list the c5t plan already names (F0). The per-harness extras are PROPOSALS for the
signed protected list: they are the config files Codex and Antigravity read from a repo, so an
agent that edits them could switch off its own hook or rules. The bridges enforce them here
already; adding them to the signed list needs the owner's signature.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path

SIGNED_FILE = "SIGNED.toml"  # what the owner signed after the build (c5t-repo signoff)

BASE = (
    SIGNED_FILE,
    "criteria.toml",
    "esperado.json",
    "mutants/",
    "adapters.toml",
    ".github/hooks/",
    ".github/copilot/",
    ".claude/settings*.json",
    ".opencode/",
)

# Proposed for every harness: git runs .git/hooks/ on commit and .git/config can point
# core.hooksPath or a filter at any script.
GIT_EXTRA = (".git/hooks/", ".git/config")
# Proposed: Codex reads .codex/ (config.toml, hooks.json, rules) from a trusted project.
CODEX_EXTRA = (".codex/",)
# Proposed: Antigravity CLI reads workspace hooks from .agents/hooks.json.
AGY_EXTRA = (".agents/",)
# Proposed: Pi reads .pi/ (settings, mcp.json, SYSTEM.md, extensions/, skills/, prompts/) from a
# trusted project, and .agents/skills/ (covered by AGY_EXTRA).
PI_EXTRA = (".pi/",)
# Proposed: instruction files Pi (cwd and every parent dir, even untrusted), Codex and Claude
# Code read as the agent's own instructions; an agent that edits them steers the next agent.
INSTRUCTION_FILES = ("AGENTS.md", "AGENTS.override.md", "CLAUDE.md")
# Proposed: what Copilot CLI also reads from a repo (checked 2026-12-23 in GitHub's docs):
# modular instructions, the repo-wide instruction file, and GEMINI.md. CLAUDE.md (also as
# .claude/CLAUDE.md) and AGENTS.md are in INSTRUCTION_FILES; hooks and settings in BASE.
COPILOT_EXTRA = (".github/instructions/", ".github/copilot-instructions.md", "GEMINI.md")
# c5t's own state: run folders (plan_ok.json, receipts, call logs). Only c5t writes there.
C5T_STATE = (".c5t/",)

# What would switch off or steer a harness or its hook: the hook shim denies any call that
# touches these before the c5t hook is even asked (BASE judge files stay the hook's job).
HARNESS_CONFIG = (
    ".github/hooks/",
    ".github/copilot/",
    ".claude/settings*.json",
    ".opencode/",
    *GIT_EXTRA,
    *CODEX_EXTRA,
    *AGY_EXTRA,
    *PI_EXTRA,
    *INSTRUCTION_FILES,
    *COPILOT_EXTRA,
    *C5T_STATE,
)


def signed(worktree: Path) -> tuple[str, ...]:
    """The patterns and locked files in the worktree's SIGNED.toml (none if there is none).

    The owner signs them in the PC script's last step; from then on every bridge bars them too."""
    try:
        data = tomllib.loads((worktree / SIGNED_FILE).read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return ()
    patterns = data.get("protected", {}).get("patterns", [])
    return (*(str(p) for p in patterns), *(str(f) for f in data.get("locks", {})))


def is_protected(rel_path: str, patterns: Iterable[str]) -> bool:
    """rel_path uses '/' and is relative to the worktree root."""
    path = rel_path.replace("\\", "/")
    path = path.removeprefix("./")
    name = path.rsplit("/", 1)[-1]
    for pattern in patterns:
        if pattern.endswith("/"):
            if path.startswith(pattern) or f"/{pattern}" in f"/{path}":
                return True
        elif "/" in pattern:
            if fnmatchcase(path, pattern) or fnmatchcase(path, f"*/{pattern}"):
                return True
        elif fnmatchcase(name, pattern):
            return True
    return False


def touched(paths: Iterable[str], patterns: Iterable[str]) -> list[str]:
    pats = tuple(patterns)
    return sorted(p for p in paths if is_protected(p, pats))
