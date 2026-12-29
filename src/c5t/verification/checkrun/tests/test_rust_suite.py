"""The full suite runs every Rust crate's tests too (rust_suite), and fails when one fails."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.checkrun import gate_rust, rust_suite

ROOT = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "pyproject.toml").is_file() and gate_rust.crates(p)
    ),
    None,
)


@pytest.mark.skipif(ROOT is None or not gate_rust._tool("cargo"), reason="no crates or no cargo")
@pytest.mark.parametrize(
    "manifest", gate_rust.crates(ROOT) if ROOT else [], ids=lambda m: m.parent.name if m else ""
)
def test_crate_tests_pass(manifest: Path) -> None:
    row = rust_suite.one(ROOT, manifest)
    assert row["ok"], row["tail"]
