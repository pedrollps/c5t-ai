"""c5t firmware pack.

Back-to-back check of a fixed-point RC low-pass filter written in C (FX-RC)
against Python references: a bit-exact Q15 model, the ideal filter in floating
point and its closed form, with an error bound derived from the Q15/Q31 format.
Renode and the real board are stubs until the PC session wires them.
"""

from c5t.verification.packs.firmware.result import CheckResult, Status

__all__ = ["CheckResult", "Status"]
