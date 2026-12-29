"""The gate's Rust steps: which crates, which commands, missing tools, a planted problem fails."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from c5t.verification.checkrun import gate, gate_rust

CARGO = """[package]\nname = "planted"\nversion = "0.1.0"\nedition = "2021"\nlicense = "MIT"\n
[dependencies]\n"""


def _crate(where, body: str = 'fn main() {\n    println!("hi");\n}\n'):
    where.mkdir(parents=True)
    (where / "Cargo.toml").write_text(CARGO, "utf-8")
    (where / "src").mkdir()
    (where / "src" / "main.rs").write_text(
        "//! A planted crate for the gate test.\n" + body, "utf-8"
    )


def test_crates_skip_fixtures_and_target(tmp_path) -> None:
    _crate(tmp_path / "src" / "a" / "rs")
    _crate(tmp_path / "crates" / "ui")
    _crate(tmp_path / "src" / "a" / "fixtures" / "x")
    _crate(tmp_path / "visuals" / "rs" / "target" / "y")
    assert gate_rust.crates(tmp_path) == [
        tmp_path / "crates" / "ui" / "Cargo.toml",
        tmp_path / "src" / "a" / "rs" / "Cargo.toml",
    ]


def test_four_steps_per_crate_and_missing_tools(tmp_path, monkeypatch) -> None:
    _crate(tmp_path / "src" / "a" / "rs")
    monkeypatch.setattr(gate_rust, "_tool", lambda name: None)
    rows = gate_rust.steps(tmp_path)
    assert [r[0] for r in rows] == [
        f"rust {s} src/a/rs" for s in ("format", "lint", "licenses", "unused deps")
    ]
    assert all(argv is None for _, argv, _ in rows)
    assert rows[0][2]["CARGO_TARGET_DIR"].endswith("src-a-rs")


def test_fresh_advisories_are_not_fetched_again(tmp_path, monkeypatch) -> None:
    _crate(tmp_path / "src" / "a" / "rs")
    monkeypatch.setattr(gate_rust, "_tool", lambda name: name)
    monkeypatch.setattr(gate_rust, "_fresh", lambda: True)
    monkeypatch.setattr(gate_rust.subprocess, "run", lambda *a, **k: pytest.fail("fetched"))
    gate_rust.refresh(tmp_path)


@pytest.mark.skipif(
    not (shutil.which("cargo") and shutil.which("cargo-clippy")),
    reason="cargo is not installed here",
)
def test_a_planted_problem_fails_the_gate(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("C5T_CARGO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("C5T_GATE_CACHE", str(tmp_path / "gate-cache.json"))
    _crate(tmp_path / "src" / "a" / "rs", "fn main() {   let x = 1;   }\n")  # unformatted, unused
    subprocess.run(
        [  # noqa: S607
            "cargo",
            "generate-lockfile",
            "--offline",
            "--manifest-path",
            str(tmp_path / "src/a/rs/Cargo.toml"),
        ],
        capture_output=True,
        check=False,
    )
    rows = {
        r["step"]: r["exit"]
        for r in gate.gate_repo({"root": str(tmp_path)}, tmp_path).evidence["steps"]
    }
    assert rows["rust format src/a/rs"] not in (0, None)
    assert rows["rust lint src/a/rs"] not in (0, None)
