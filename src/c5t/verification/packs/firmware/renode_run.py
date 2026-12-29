"""Run a firmware ELF on Renode with no window and return what one UART printed."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent / "renode"
G474_REPL = HERE / "stm32g474.repl"
HELLO_C = HERE / "hello_usart2.c"
LINK_LD = HERE / "link.ld"


class RenodeMissingError(RuntimeError):
    """Renode, or the compiler for the test program, is not on this machine."""


def renode_bin() -> str:
    """C5T_RENODE if set, else `renode` on PATH."""
    found = os.environ.get("C5T_RENODE") or shutil.which("renode")
    if not found:
        raise RenodeMissingError("Renode not found: set C5T_RENODE or put renode on PATH")
    return found


def build_hello(out: Path) -> Path:
    """Build the USART2 test program for the G474 with clang and lld (no vendor SDK)."""
    clang = shutil.which("clang")
    if not clang or not shutil.which("ld.lld"):
        raise RenodeMissingError("clang and ld.lld are needed to build the test program")
    cmd = [
        clang, "--target=thumbv7em-none-eabihf", "-mcpu=cortex-m4", "-mfpu=fpv4-sp-d16",
        "-Os", "-ffreestanding", "-nostdlib", "-fuse-ld=lld", f"-Wl,-T,{LINK_LD}",
        "-o", str(out), str(HELLO_C),
    ]  # fmt: skip
    subprocess.run(
        cmd, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return out


def script(elf: Path, repl: Path, uart: str, log: Path, seconds: float) -> str:
    """The Renode monitor commands: load the platform and ELF, log the UART, run, quit."""
    return "\n".join(
        [
            "mach create",
            f"machine LoadPlatformDescription @{repl}",
            f"sysbus LoadELF @{elf}",
            f"{uart} CreateFileBackend @{log} true",
            f'emulation RunFor "{seconds}"',
            "quit",
        ]
    )


def run(elf: Path, repl: Path = G474_REPL, uart: str = "usart2", seconds: float = 0.05) -> str:
    """Run `elf` on `repl` and return the UART's text; raises on a Renode error."""
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "uart.txt"
        resc = Path(tmp) / "run.resc"
        resc.write_text(script(elf, repl, uart, log, seconds), encoding="utf-8", newline="\n")
        # --console needs a real terminal, so the script goes in through -e include.
        done = subprocess.run(
            [renode_bin(), "--disable-gui", "--plain", "-e", f"include @{resc}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        if done.returncode != 0 and not text:
            tail = (done.stdout + done.stderr).strip().splitlines()[-5:]
            raise RuntimeError("Renode failed: " + " | ".join(tail))
        return text
