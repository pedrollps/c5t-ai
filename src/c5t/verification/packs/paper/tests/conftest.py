"""Paper test setup: the suite plays the human, so agent markers are cleared.

It also points the attestation key at a throwaway file, so no test ever reads
the real human-only key and every receipt the suite writes is signed.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from c5t.verification.packs.paper.cli import AGENT_ENV_MARKERS
from c5t.verification.packs.paper.receipts import ATTEST_KEY_ENV


@pytest.fixture(autouse=True)
def _no_agent_markers(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in AGENT_ENV_MARKERS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def attest_key(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh 32-byte test key, set through ``C5T_ATTEST_KEY``."""
    path = tmp_path_factory.mktemp("attest") / "attest.key"
    path.write_bytes(os.urandom(32))
    monkeypatch.setenv(ATTEST_KEY_ENV, str(path))
    return path
