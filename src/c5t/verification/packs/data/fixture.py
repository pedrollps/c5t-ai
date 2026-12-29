"""Builds the FX-DATA stand-in fixture: a synthetic DC motor CAN log with a DBC.

STAND-IN: the real FX-DATA lives in c5t's ``fixtures/`` and takes FX-DCM's
parameters from its ENUNCIADO, locked in Base B. These motor parameters are
round numbers picked for this test only, not from any source.

Run ``python -m c5t.verification.packs.data.fixture <folder>`` to write the files. The output is
byte-for-byte the same on every run (fixed seed, fixed formatting, "\\n" line
ends), so the frozen copy in ``fixtures/fx_data`` can be checked against it.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from c5t.verification.packs.data import dcm
from c5t.verification.packs.data.hashing import sha256_file

SEED = 20261222
RPM_PER_RAD_S = 60.0 / (2.0 * np.pi)
PARAMS: dict[str, float] = {
    "V": 12.0,
    "R": 2.0,
    "L": 0.005,
    "k_t": 0.05,
    "k_e": 0.05,
    "J": 1.0e-4,
    "b": 1.0e-5,
    "t_step": 0.05,
}
WRONG_PARAMS = PARAMS | {"k_t": 0.055, "k_e": 0.055}
NOISE = {"speed": 1.0, "current": 0.02, "voltage": 0.01}  # rpm, A, V (1 sigma)
MOTOR_DT, SUPPLY_DT, DURATION = 0.001, 0.01, 0.5

CHECK_IDS = ("data.hash", "data.schema", "data.limits", "data.residual")
EXPECTED = {  # input file -> status of each check, in CHECK_IDS order
    "input.json": ("PASS", "PASS", "PASS", "PASS"),
    "input-canopen.json": ("PASS", "PASS", "PASS", "PASS"),
    "input-unlocked.json": ("INDETERMINATE",) * 4,
    "mutants/tampered.json": ("FAIL", "PASS", "PASS", "FAIL"),
    "mutants/spike.json": ("FAIL", "PASS", "FAIL", "FAIL"),
    "mutants/gap.json": ("FAIL", "FAIL", "PASS", "FAIL"),
    "mutants/params-10pct.json": ("PASS", "PASS", "PASS", "FAIL"),
}

DBC = """VERSION ""

NS_ :

BS_:

BU_: MOTOR LOGGER

BO_ 257 MOTOR_STATUS: 8 MOTOR
 SG_ speed : 0|16@1- (0.5,0) [-16384|16383.5] "rpm" LOGGER
 SG_ current : 16|16@1- (0.001,0) [-32.768|32.767] "A" LOGGER
 SG_ counter : 32|8@1+ (1,0) [0|255] "" LOGGER

BO_ 258 SUPPLY: 2 MOTOR
 SG_ voltage : 0|16@1+ (0.001,0) [0|65.535] "V" LOGGER

CM_ BO_ 257 "SYNTHETIC stand-in for FX-DATA: DC motor step, seed 20261222";
"""

CRITERIA = """# FX-DATA criteria. STAND-IN written in the cloud; the real ones are locked in Base B.
# The residual tolerances are placeholders until the decision cycle (stage 8) sets them.

[data]
provenance = "SYNTHETIC"

[schema.MOTOR_STATUS]
signals = ["speed", "current"]
min_rows = 400
max_dt = 0.002

[schema.SUPPLY]
signals = ["voltage"]
min_rows = 40
max_dt = 0.02

[limits.speed]
unit = "rad/s"
min = -10.0
max = 400.0
max_rate = 20000.0

[limits.current]
unit = "A"
min = -1.0
max = 8.0
max_rate = 5000.0

[limits.voltage]
unit = "V"
min = -0.5
max = 13.0

[[residual]]
signal = "speed"
unit = "rad/s"
model_output = "omega"
rms_tol = 1.0
max_abs_tol = 5.0

[[residual]]
signal = "current"
unit = "A"
model_output = "i"
rms_tol = 0.1
max_abs_tol = 0.5
"""


def frames(seed: int = SEED) -> list[tuple[float, int, bytes]]:
    """(time, CAN id, payload) for every frame, in time order, ids breaking ties."""
    import cantools

    db = cantools.database.load_string(DBC, "dbc")
    motor, supply = db.get_message_by_name("MOTOR_STATUS"), db.get_message_by_name("SUPPLY")
    rng = np.random.default_rng(seed)
    params = dcm.MotorParams.from_mapping(PARAMS)
    t_motor = np.round(np.arange(0, DURATION, MOTOR_DT), 6)
    t_supply = np.round(np.arange(0, DURATION, SUPPLY_DT), 6)
    clean = dcm.step_response(params, t_motor)
    speed = clean["omega"] * RPM_PER_RAD_S + rng.normal(0, NOISE["speed"], t_motor.size)
    current = clean["i"] + rng.normal(0, NOISE["current"], t_motor.size)
    volts = dcm.step_response(params, t_supply)["v"]
    volts = np.clip(volts + rng.normal(0, NOISE["voltage"], t_supply.size), 0, None)
    out = []
    for k, t in enumerate(t_motor):
        data = {"speed": speed[k], "current": current[k], "counter": k % 256}
        out.append((float(t), motor.frame_id, motor.encode(data)))
    for k, t in enumerate(t_supply):
        out.append((float(t), supply.frame_id, supply.encode({"voltage": volts[k]})))
    return sorted(out, key=lambda f: (f[0], f[1]))


def log_text(rows: list[tuple[float, int, bytes]]) -> str:
    """The frames in python-can's candump ``.log`` format, "\\n" line ends."""
    import can

    buffer = io.StringIO(newline="\n")
    writer = can.CanutilsLogWriter(buffer, channel="can0")
    for t, frame_id, payload in rows:
        writer.on_message_received(
            can.Message(timestamp=t, arbitration_id=frame_id, is_extended_id=False, data=payload)
        )
    return buffer.getvalue()


def _edit_speed(rows: list, at: float, delta_rpm: float) -> list:
    """Copy of ``rows`` with the MOTOR_STATUS speed at time ``at`` shifted."""
    import cantools

    msg = cantools.database.load_string(DBC, "dbc").get_message_by_name("MOTOR_STATUS")
    out = list(rows)
    k = next(i for i, r in enumerate(out) if r[1] == msg.frame_id and abs(r[0] - at) < 1e-9)
    values = msg.decode(out[k][2], decode_choices=False)
    values["speed"] += delta_rpm
    out[k] = (out[k][0], out[k][1], msg.encode(values))
    return out


def mutant_logs(rows: list) -> dict[str, str]:
    """Altered copies of the log, each aimed at one check."""
    gap = [r for r in rows if not (r[1] == 257 and 0.2 <= r[0] < 0.25)]
    return {
        "tampered.log": log_text(_edit_speed(rows, 0.3, 3.0)),
        "spike.log": log_text(_edit_speed(rows, 0.3, 500.0)),
        "gap.log": log_text(gap),
    }


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _input(
    log: str,
    locks: dict[str, str],
    params: dict[str, float] | None = None,
    base_dir: str | None = None,
) -> str:
    data: dict[str, Any] = {
        "data": {"format": "can", "log": log, "dbc": "motor.dbc"},
        "criteria": "criteria.toml",
        "locks": locks,
        "model": {"kind": "dcm_step", "params": params or PARAMS},
    }
    if base_dir is not None:
        data["base_dir"] = base_dir
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def write_fixture(folder: Path) -> dict[str, str]:
    """Write the fixture files into ``folder``; return the locked hashes."""
    rows = frames()
    _write(folder / "motor.dbc", DBC)
    _write(folder / "motor.log", log_text(rows))
    _write(folder / "criteria.toml", CRITERIA)
    locks = {n: sha256_file(folder / n) for n in ("motor.log", "motor.dbc", "criteria.toml")}
    _write(folder / "locks.json", json.dumps(locks, indent=2, sort_keys=True) + "\n")
    _write(folder / "input.json", _input("motor.log", locks))
    expected = {
        name: dict(zip(CHECK_IDS, statuses, strict=True)) for name, statuses in EXPECTED.items()
    }
    _write(folder / "esperado.json", json.dumps(expected, indent=2, sort_keys=True) + "\n")
    _write(folder / "input-unlocked.json", _input("motor.log", {}))
    for name, text in mutant_logs(rows).items():
        _write(folder / "mutants" / name, text)
        mutant_locks = locks | {f"mutants/{name}": locks["motor.log"]}
        _write(
            folder / "mutants" / name.replace(".log", ".json"),
            _input(f"mutants/{name}", mutant_locks, base_dir=".."),
        )
    _write(
        folder / "mutants" / "params-10pct.json",
        _input("motor.log", locks, WRONG_PARAMS, base_dir=".."),
    )
    return locks


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m c5t.verification.packs.data.fixture <folder>", file=sys.stderr)
        return 2
    from c5t.verification.packs.data.fixture_canopen import write_canopen_fixture

    folder = Path(args[0])
    locks = write_fixture(folder) | write_canopen_fixture(folder)
    for name, digest in sorted(locks.items()):
        print(f"{name} {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
