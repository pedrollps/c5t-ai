"""CANopen reader: decode a node's TPDOs from a CAN log with the node's EDS.

canopen parses the EDS (``$NODEID`` resolved, ``Factor`` and ``Unit`` read) and
decodes each mapped value; this module only walks the TPDO mappings
(0x1800+n communication, 0x1A00+n mapping) and splits frames by them.

Input keys: ``log``, ``eds``, ``node_id`` (1 to 127), optional ``tables``
(rename, e.g. ``{"TPDO1": "MOTOR_STATUS"}``) and ``units`` (override the EDS units).
Only byte-aligned mappings are supported; anything else is refused as bad input.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from c5t.verification.packs.data.dataset import TIME, DataSet, frame_from_rows
from c5t.verification.packs.data.result import InputError
from c5t.verification.packs.data.sources import decoded_frames, import_tool, resolve

PDO_INVALID = 0x80000000
MAX_TPDOS = 512


@dataclass(frozen=True)
class Tpdo:
    name: str
    cob_id: int
    variables: tuple[Any, ...]

    def decode(self, payload: bytes) -> dict[str, float]:
        values, offset = {}, 0
        for var in self.variables:
            size = len(var)
            if size % 8:
                raise InputError(f"{var.name}: mapping of {size} bits is not byte-aligned")
            chunk = payload[offset // 8 : (offset + size) // 8]
            values[var.name] = float(var.decode_phys(var.decode_raw(chunk)))
            offset += size
        return values


def _od_value(var: Any) -> int:
    return int(var.value if var.value is not None else var.default)


def _mapped(od: Any, entry: int) -> Any:
    index, sub = entry >> 16, (entry >> 8) & 0xFF
    obj = od[index]
    return obj if not hasattr(obj, "subindices") else obj[sub]


def tpdos(od: Any) -> list[Tpdo]:
    """Every enabled TPDO of the object dictionary, in TPDO number order."""
    found = []
    for n in range(MAX_TPDOS):
        if 0x1800 + n not in od or 0x1A00 + n not in od:
            continue
        cob = _od_value(od[0x1800 + n][1])
        if cob & PDO_INVALID:
            continue
        mapping = od[0x1A00 + n]
        count = _od_value(mapping[0])
        variables = tuple(_mapped(od, _od_value(mapping[k])) for k in range(1, count + 1))
        found.append(Tpdo(f"TPDO{n + 1}", cob & 0x1FFFFFFF, variables))
    return found


def _node_id(spec: Mapping[str, Any]) -> int:
    node_id = spec.get("node_id")
    if isinstance(node_id, bool) or not isinstance(node_id, int) or not 1 <= node_id <= 127:
        raise InputError("data.node_id must be an integer from 1 to 127")
    return node_id


def _load_od(canopen: Any, eds: Path, node_id: int) -> Any:
    try:
        return canopen.import_od(str(eds), node_id)
    except Exception as exc:  # canopen raises several parse error types
        raise InputError(f"cannot read EDS: {exc}") from exc


def read_canopen(spec: Mapping[str, Any], base: Path) -> DataSet:
    canopen = import_tool("canopen", "canopen")
    can = import_tool("can", "python-can")
    log, eds = resolve(base, spec.get("log"), "log"), resolve(base, spec.get("eds"), "eds")
    maps = {p.cob_id: p for p in tpdos(_load_od(canopen, eds, _node_id(spec)))}
    if not maps:
        raise InputError("the EDS has no enabled TPDO")
    rows: dict[str, list[dict[str, float]]] = {p.name: [] for p in maps.values()}
    counts = {"frames": 0, "unknown_ids": 0, "bad_frames": 0}
    for msg in decoded_frames(can, log):
        counts["frames"] += 1
        pdo = maps.get(msg.arbitration_id)
        if pdo is None:
            counts["unknown_ids"] += 1
            continue
        try:
            rows[pdo.name].append({TIME: float(msg.timestamp), **pdo.decode(bytes(msg.data))})
        except (ValueError, TypeError, OverflowError):  # short or malformed payload
            counts["bad_frames"] += 1
    return _dataset(spec, maps, rows, counts, {"log": log, "eds": eds})


def _dataset(
    spec: Mapping[str, Any], maps: dict[int, Tpdo], rows: dict, counts: dict, files: dict[str, Path]
) -> DataSet:
    rename = spec.get("tables", {})
    overrides = spec.get("units", {})
    if not isinstance(rename, Mapping) or not isinstance(overrides, Mapping):
        raise InputError("data.tables and data.units must be objects")
    tables, units = {}, {}
    for pdo in maps.values():
        if rows[pdo.name]:
            columns = [v.name for v in pdo.variables]
            tables[str(rename.get(pdo.name, pdo.name))] = frame_from_rows(rows[pdo.name], columns)
            units |= {v.name: str(overrides.get(v.name, v.unit or "1")) for v in pdo.variables}
    return DataSet(tables, units, files, "canopen", counts)
