"""CANopen copy of the FX-DATA stand-in: the same frames as TPDOs of node 5.

TPDO1 (COB-ID 0x185) carries speed, current and counter exactly as the DBC's
MOTOR_STATUS does; TPDO2 (0x285) carries voltage as SUPPLY does. Decoded with the
EDS, the tables must equal the DBC ones bit for bit: two decoders, same data.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

from c5t.verification.packs.data.fixture import PARAMS, _write, frames, log_text
from c5t.verification.packs.data.hashing import sha256_file

NODE_ID = 5
REMAP = {257: (0x180 + NODE_ID, 5), 258: (0x280 + NODE_ID, 2)}  # DBC id -> (COB-ID, bytes)
OBJECTS = (  # name, index, data type name, factor, unit
    ("speed", 0x2000, "INTEGER16", 0.5, "rpm"),
    ("current", 0x2001, "INTEGER16", 0.001, "A"),
    ("counter", 0x2002, "UNSIGNED8", 1, ""),
    ("voltage", 0x2003, "UNSIGNED16", 0.001, "V"),
)
TPDOS = ((1, 0x180, ((0x2000, 16), (0x2001, 16), (0x2002, 8))), (2, 0x280, ((0x2003, 16),)))
TABLES = {"TPDO1": "MOTOR_STATUS", "TPDO2": "SUPPLY"}


def _var(odm, name, index, sub, data_type, default, factor=1, unit="", mappable=False):
    var = odm.ODVariable(name, index, sub)
    var.data_type, var.default, var.access_type = data_type, default, "ro"
    var.factor, var.unit, var.pdo_mappable = factor, unit, mappable
    return var


def _record(odm, name: str, index: int, members: list[tuple[str, int, int]]):
    from canopen.objectdictionary import datatypes as dt

    record = odm.ODRecord(name, index)
    for sub, (member, data_type, default) in enumerate(members):
        record.add_member(_var(odm, member, index, sub, getattr(dt, data_type), default))
    return record


def build_od():
    from canopen import objectdictionary as odm
    from canopen.objectdictionary import datatypes as dt

    od = odm.ObjectDictionary()
    od.node_id = NODE_ID
    od.add_object(_var(odm, "Device type", 0x1000, 0, dt.UNSIGNED32, 0))
    od.add_object(_var(odm, "Error register", 0x1001, 0, dt.UNSIGNED8, 0))
    for name, index, type_name, factor, unit in OBJECTS:
        od.add_object(_var(odm, name, index, 0, getattr(dt, type_name), 0, factor, unit, True))
    for number, base, entries in TPDOS:
        com = 0x1800 + number - 1
        od.add_object(
            _record(
                odm,
                f"TPDO {number} communication parameter",
                com,
                [
                    ("Highest sub-index supported", "UNSIGNED8", 2),
                    ("COB-ID used by TPDO", "UNSIGNED32", base + NODE_ID),
                    ("Transmission type", "UNSIGNED8", 254),
                ],
            )
        )
        mapped = [
            (f"Mapped object {k}", "UNSIGNED32", (i << 16) | bits)
            for k, (i, bits) in enumerate(entries, 1)
        ]
        od.add_object(
            _record(
                odm,
                f"TPDO {number} mapping parameter",
                0x1A00 + number - 1,
                [("Number of mapped objects", "UNSIGNED8", len(entries)), *mapped],
            )
        )
    return od


def eds_text() -> str:
    """The EDS with its date and time lines fixed, so the bytes never change."""
    import canopen

    buffer = io.StringIO()
    canopen.export_od(build_od(), buffer, doc_type="eds")
    text = re.sub(r"(?m)^(Creation|Modification)Date=.*$", r"\1Date=12-22-2026", buffer.getvalue())
    text = re.sub(r"(?m)^(Creation|Modification)Time=.*$", r"\1Time=12:00PM", text)
    # CANopen emits a set whose iteration order differs across platforms.
    order = (800, 20, 500, 1000, 125, 10, 50, 250)
    lines = text.splitlines(keepends=True)
    indexes = [i for i, line in enumerate(lines) if line.startswith("BaudRate_")]
    rates = {int(lines[i].split("=")[0].split("_")[1]): lines[i] for i in indexes}
    if set(rates) == set(order) and len(indexes) == len(order):
        for i, rate in zip(indexes, order, strict=True):
            lines[i] = rates[rate]
    return "".join(lines).replace("\r\n", "\n")


def write_canopen_fixture(folder: Path) -> dict[str, str]:
    """Write the CANopen files next to the DBC ones (call after ``write_fixture``)."""
    rows = [(t, REMAP[i][0], payload[: REMAP[i][1]]) for t, i, payload in frames()]
    _write(folder / "motor.eds", eds_text())
    _write(folder / "motor-canopen.log", log_text(rows))
    locks = {n: sha256_file(folder / n) for n in ("motor-canopen.log", "motor.eds")}
    locks["criteria.toml"] = sha256_file(folder / "criteria.toml")
    all_locks = json.loads((folder / "locks.json").read_text("utf-8")) | locks
    _write(folder / "locks.json", json.dumps(all_locks, indent=2, sort_keys=True) + "\n")
    data = {
        "data": {
            "format": "canopen",
            "log": "motor-canopen.log",
            "eds": "motor.eds",
            "node_id": NODE_ID,
            "tables": TABLES,
        },
        "criteria": "criteria.toml",
        "locks": locks,
        "model": {"kind": "dcm_step", "params": PARAMS},
    }
    _write(folder / "input-canopen.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
    return locks
