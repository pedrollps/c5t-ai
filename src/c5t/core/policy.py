"""Policy values for the C5T harness.

The operator identity is configuration, not a callsign and not a hardcoded
username inside the state machine.
"""

from __future__ import annotations

import os
from typing import Final

AGENT_ENV_MARKERS: Final[tuple[str, ...]] = (
    "C5T_AGENT",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CODEX_SANDBOX",
    "CURSOR_AGENT",
    "OPENCODE",
)


DEFAULT_OPERATOR_ID = "owner"


def operator_id() -> str:
    """Return the configured human operator id (default: the owner)."""
    return os.environ.get("C5T_OPERATOR_ID", DEFAULT_OPERATOR_ID)
