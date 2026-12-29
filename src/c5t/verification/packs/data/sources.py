"""Readers that turn files into a DataSet.

- ``can``: a CAN log read by python-can (``.log``, ``.asc``, ``.blf``, ``.csv``, ``.trc``)
  decoded with a DBC by cantools;
- ``canopen``: a CAN log whose TPDOs are decoded with an EDS by canopen
  (see ``canopen_source``);
- ``csv``: a plain table with a time column, units given in the input.

The libraries are imported inside the readers, so a missing one becomes a
``ToolMissingError`` (SKIPPED or FAIL in the check) instead of an import crash.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from c5t.verification.packs.data import candump
from c5t.verification.packs.data.dataset import TIME, DataSet, frame_from_rows
from c5t.verification.packs.data.result import InputError, ToolMissingError


def resolve(base: Path, value: Any, key: str) -> Path:
    """A file named in the input, relative to the input's folder."""
    if not isinstance(value, str) or not value:
        raise InputError(f"data.{key} must be a file path")
    path = Path(value)
    path = path if path.is_absolute() else base / path
    if not path.is_file():
        raise InputError(f"data.{key}: file not found: {value}")
    return path


def import_tool(module: str, dist: str) -> Any:
    try:
        return __import__(module)
    except ImportError as exc:
        raise ToolMissingError(f"tool_missing: {dist}") from exc


def read_can_dbc(spec: Mapping[str, Any], base: Path) -> DataSet:
    """Decode a CAN log with a DBC. Unknown ids and undecodable frames are counted."""
    can = import_tool("can", "python-can")
    cantools = import_tool("cantools", "cantools")
    log, dbc = resolve(base, spec.get("log"), "log"), resolve(base, spec.get("dbc"), "dbc")
    try:
        db = cantools.database.load_file(str(dbc))
    except Exception as exc:  # cantools raises several parse error types
        raise InputError(f"cannot read DBC: {exc}") from exc
    rows: dict[str, list[dict[str, float]]] = {m.name: [] for m in db.messages}
    counts = {"frames": 0, "unknown_ids": 0, "bad_frames": 0}
    for msg in decoded_frames(can, log):
        counts["frames"] += 1
        _decode_dbc_frame(db, msg, rows, counts)
    tables, units = {}, {}
    for message in db.messages:
        if rows[message.name]:
            columns = [s.name for s in message.signals]
            tables[message.name] = frame_from_rows(rows[message.name], columns)
            units |= {s.name: s.unit or "1" for s in message.signals}
    return DataSet(tables, units, {"log": log, "dbc": dbc}, "can", counts)


def decoded_frames(can, log):
    fast = candump.frames(log)
    return read_frames(can, log) if fast is None else fast


def read_frames(can: Any, log: Path) -> list[Any]:
    try:
        with can.LogReader(str(log)) as reader:
            frames = [m for m in reader if not (m.is_error_frame or m.is_remote_frame)]
    except Exception as exc:  # python-can raises ValueError, OSError, parse errors
        raise InputError(f"cannot read CAN log: {exc}") from exc
    return frames


def _decode_dbc_frame(db: Any, msg: Any, rows: dict, counts: dict[str, int]) -> None:
    try:
        message = db.get_message_by_frame_id(msg.arbitration_id)
    except KeyError:
        counts["unknown_ids"] += 1
        return
    try:
        values = message.decode(bytes(msg.data), decode_choices=False)
    except Exception:  # wrong length or out-of-range bits
        counts["bad_frames"] += 1
        return
    rows[message.name].append({TIME: float(msg.timestamp), **values})


def _csv_table(path: Path) -> pd.DataFrame:
    # Preserve each binary64 sample emitted by to_csv for the exact table hash.
    # pandas 3.1 made round-trip parsing the default and deprecated the flag.
    version = tuple(map(int, pd.__version__.split(".")[:2]))
    options = {} if version >= (3, 1) else {"float_precision": "round_trip"}
    return pd.read_csv(path, **options)


def read_csv(spec: Mapping[str, Any], base: Path) -> DataSet:
    """A CSV table: ``time_column`` (default ``time``) in seconds, units from the input."""
    path = resolve(base, spec.get("csv"), "csv")
    units = spec.get("units")
    if not isinstance(units, Mapping) or not units:
        raise InputError("data.units must map each signal to its unit")
    time_column = str(spec.get("time_column", TIME))
    try:
        frame = _csv_table(path)
    except Exception as exc:  # pandas raises several parser errors
        raise InputError(f"cannot read CSV: {exc}") from exc
    if time_column not in frame.columns:
        raise InputError(f"CSV has no time column {time_column!r}")
    frame = frame.rename(columns={time_column: TIME})
    signals = [str(c) for c in units]
    lost = [s for s in signals if s not in frame.columns]
    if lost:
        raise InputError(f"CSV lacks signals named in data.units: {lost}")
    table = frame[[TIME, *signals]].apply(pd.to_numeric, errors="coerce").astype("float64")
    name = str(spec.get("table", path.stem))
    return DataSet({name: table}, {str(k): str(v) for k, v in units.items()}, {"csv": path}, "csv")


def _read_canopen(spec: Mapping[str, Any], base: Path) -> DataSet:
    from c5t.verification.packs.data.canopen_source import read_canopen

    return read_canopen(spec, base)


READERS: dict[str, Callable[[Mapping[str, Any], Path], DataSet]] = {
    "can": read_can_dbc,
    "canopen": _read_canopen,
    "csv": read_csv,
}


def load(spec: Any, base: Path) -> DataSet:
    """Pick the reader from ``data.format`` (or from which keys are present)."""
    if not isinstance(spec, Mapping):
        raise InputError("data must be an object")
    kind = spec.get("format") or _guess(spec)
    if kind not in READERS:
        raise InputError(f"unknown data.format {kind!r}; known: {sorted(READERS)}")
    return READERS[kind](spec, base)


def _guess(spec: Mapping[str, Any]) -> str:
    if "csv" in spec:
        return "csv"
    return "canopen" if "eds" in spec else "can"
