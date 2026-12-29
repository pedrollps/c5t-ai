"""Tests for the Renode runner: the draft STM32G474 platform boots and prints over USART2."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from c5t.verification.packs.firmware import renode_run


def _have_renode() -> bool:
    try:
        renode_run.renode_bin()
    except renode_run.RenodeMissingError:
        return False
    return True


needs_clang = pytest.mark.skipif(
    not (shutil.which("clang") and shutil.which("ld.lld")), reason="clang or ld.lld missing"
)
needs_renode = pytest.mark.skipif(not _have_renode(), reason="Renode missing (C5T_RENODE)")


def test_script_loads_platform_elf_and_uart(tmp_path: Path) -> None:
    elf, log = tmp_path / "a.elf", tmp_path / "u"
    text = renode_run.script(elf, renode_run.G474_REPL, "usart2", log, 0.1)
    lines = text.splitlines()
    assert lines[0] == "mach create"
    assert lines[1].endswith("stm32g474.repl")
    assert "usart2 CreateFileBackend" in lines[3]
    assert lines[-1] == "quit"


def test_missing_renode_is_named(monkeypatch) -> None:
    monkeypatch.delenv("C5T_RENODE", raising=False)
    monkeypatch.setattr(renode_run.shutil, "which", lambda _name: None)
    with pytest.raises(renode_run.RenodeMissingError, match="C5T_RENODE"):
        renode_run.renode_bin()


def test_platform_names_what_it_leaves_out() -> None:
    text = renode_run.G474_REPL.read_text("utf-8")
    assert 'cpuType: "cortex-m4f"' in text
    for tag in ("FDCAN1_2", "ADC1_5", "HRTIM1"):
        assert f'"{tag}"' in text


@needs_clang
@needs_renode
def test_g474_draft_boots_and_prints(tmp_path: Path) -> None:
    elf = renode_run.build_hello(tmp_path / "hello.elf")
    assert renode_run.run(elf) == "c5t stm32g474 ok\n"
