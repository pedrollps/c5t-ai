"""Compares the case and criteria files with the hashes locked for them (stand-in for Base B)."""

from __future__ import annotations

from c5t.core.locked import LockState, named
from c5t.core.locked import check_lock as check

__all__ = ["LockState", "check", "named"]
