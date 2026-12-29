"""Tests for the context assembler: same state same hash, 10 KB cap, scrubbing, slices."""

from __future__ import annotations

from pathlib import Path

from c5t.memory.store import handoff
from c5t.memory.store.assembler import Request, assemble
from c5t.memory.store.attempts import Attempts
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import SMALL


def _setup(tmp_path: Path) -> tuple[MemoryStore, Attempts, Path]:
    store = MemoryStore()
    store.add_many(SMALL)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ratio.py").write_text('"""Ratio."""\n\ndef kp():\n    return 2.5\n')
    return store, Attempts(store), tmp_path


def test_same_state_same_hash_and_order(tmp_path: Path) -> None:
    store, attempts, root = _setup(tmp_path)
    req = Request("ratio_control", "I-1", symbols=(("src/ratio.py", ("kp",)),), root=root)
    one, two = assemble(store, attempts, req), assemble(store, attempts, req)
    assert one.context_hash == two.context_hash and one.text == two.text
    assert one.text.index("Fixed context") < one.text.index("## Code")
    assert "def kp():" in one.text and one.missing_symbols == []
    attempts.record("I-1", "1" * 64, "fail", "aaaa1111")
    three = assemble(store, attempts, req)
    assert three.context_hash != one.context_hash and "#1 fail" in three.text
    assert three.as_of_seq["attempts"] == 1 and three.as_of_seq["items"] == len(SMALL)


def test_cap_cuts_from_the_end_and_says_so(tmp_path: Path) -> None:
    store, attempts, root = _setup(tmp_path)
    big = "\n".join(f"def f{n}():\n    return {n}" for n in range(400))
    (root / "src" / "big.py").write_text(big)
    names = tuple(f"f{n}" for n in range(400))
    req = Request(
        "ratio_control", "I-1", symbols=(("src/big.py", names),), root=root, max_bytes=4096
    )
    out = assemble(store, attempts, req)
    assert out.size_bytes <= 4096 and out.cut
    assert "Fixed context" in out.text


def test_handoffs_brake_scrub_and_missing_symbols(tmp_path: Path) -> None:
    store, attempts, root = _setup(tmp_path)
    folder = tmp_path / "handoffs"
    env = handoff.Envelope("WISHLIST", "I-1", "pi", "need data", "k", wish="the clutch map")
    handoff.write(folder, env)
    for d in ("1", "2", "3"):
        attempts.record("I-1", d * 64, "fail", "aaaa1111")
    (root / "src" / "keys.py").write_text('def k():\n    return "ghp_' + "a" * 36 + '"\n')
    symbols = (("src/keys.py", ("k", "gone")), ("src/missing.py", ("x",)))
    out = assemble(store, attempts, Request("ratio_control", "I-1", folder, symbols, root))
    assert "WISHLIST" in out.text and "the clutch map" in out.text and "BRAKE ON" in out.text
    assert "ghp_" not in out.text and "github-token" in out.scrubbed
    assert "src/keys.py:gone" in out.missing_symbols
    assert any(m.startswith("src/missing.py:x") for m in out.missing_symbols)
