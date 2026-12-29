"""Names vulture cannot see being used: dataclass fields read through asdict (they
end up in the evidence), and helpers for steps written on the PC. Pass this file to
vulture together with src/."""

from c5t.verification.packs.firmware.compare import SignalReport
from c5t.verification.packs.firmware.readback import run_step

SignalReport.samples
run_step  # used by hardware steps written on the PC, and by the tests
