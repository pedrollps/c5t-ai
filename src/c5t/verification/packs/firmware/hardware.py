"""Stubs for the two runs that need the PC: Renode emulation and the real board.

Neither runs in the cloud. Both are wired into CHECKS so the judge can already
ask for them and gets an honest answer:

- ``firmware.renode``: no ``renode`` on PATH gives tool_missing (SKIPPED when
  optional, else FAIL). With Renode present it is still INDETERMINATE until the
  PC session writes :func:`run_renode`.
- ``firmware.board``: never flashes anything. Flashing a board always needs
  the owner's OK (plan rule 10), so this stays INDETERMINATE until that step exists
  and asks them.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from c5t.verification.packs.firmware.result import CheckResult, Status, ToolMissingError
from c5t.verification.packs.firmware.verdict import input_error, tool_missing

RENODE_PLATFORM = "STM32G474 (check Renode support on the PC: plan section 14)"


def find_renode() -> str:
    path = shutil.which("renode")
    if not path:
        raise ToolMissingError("renode not on PATH")
    return path


def run_renode(renode: str, elf: Path, x: Sequence[int]) -> list[int]:
    """To write on the PC: boot ``elf`` in Renode, feed ``x``, read the Q15 outputs.

    Expected shape: build rc_lpf_q15.c with arm-none-eabi-gcc (-mcpu=cortex-m4
    -mthumb) into a small ELF that reads samples from a buffer and writes outputs
    to a buffer or UART; a .resc script loads it on the platform; the outputs are
    compared bit-exact with q15.model_q15, like the host harness.
    """
    raise NotImplementedError(
        f"Renode run not written yet ({renode}, {elf}, {len(x)} samples, {RENODE_PLATFORM})"
    )


def check_renode(data: Mapping[str, Any], ctx: object = None) -> CheckResult:
    del ctx
    if not isinstance(data, Mapping):
        return input_error(TypeError("input must be an object"))
    evidence: dict[str, Any] = {"platform": RENODE_PLATFORM}
    try:
        evidence["renode"] = find_renode()
        run_renode(evidence["renode"], Path(str(data.get("elf", ""))), [])
    except ToolMissingError as exc:
        return tool_missing(exc, bool(data.get("optional", False)), evidence)
    except NotImplementedError as exc:
        return CheckResult(None, "", Status.INDETERMINATE, evidence, f"not run: {exc}")
    return CheckResult(None, "", Status.INDETERMINATE, evidence, "not run")


def check_board(data: Mapping[str, Any], ctx: object = None) -> CheckResult:
    del data, ctx
    return CheckResult(
        None,
        "",
        Status.INDETERMINATE,
        {"flashed": False, "postcondition": "read back the flashed image (firmware.readback)"},
        "not run: flashing a board needs the owner's OK (plan rule 10); step not written yet",
    )
