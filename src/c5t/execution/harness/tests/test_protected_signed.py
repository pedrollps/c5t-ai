"""SIGNED.toml: what the owner signed after the build is barred for every bridge."""

from pathlib import Path

from c5t.execution.harness.protected import BASE, is_protected, signed


def test_signed_patterns_and_locked_files(tmp_path: Path) -> None:
    assert signed(tmp_path) == ()
    (tmp_path / "SIGNED.toml").write_text(
        '[signed]\nitems = [2, 3]\n[protected]\npatterns = [".codex/", "AGENTS.md"]\n'
        '[locks]\n"src/c5t/verification/bugbench/cheats.py" = "sha256:ab"\n'
    )
    pats = signed(tmp_path)
    assert ".codex/" in pats and "src/c5t/verification/bugbench/cheats.py" in pats
    assert is_protected("src/c5t/verification/bugbench/cheats.py", pats)
    assert is_protected("SIGNED.toml", BASE)
    (tmp_path / "SIGNED.toml").write_text("not toml [")
    assert signed(tmp_path) == ()
