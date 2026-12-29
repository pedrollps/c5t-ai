"""Schema check with pandera: columns present, floats, finite, time increasing.

One pandera ``DataFrameSchema`` per table in the criteria. Extra columns are allowed
(a CAN message can carry signals the criteria don't mention).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from c5t.verification.packs.data.criteria import TableSchema
from c5t.verification.packs.data.dataset import TIME, DataSet
from c5t.verification.packs.data.result import ToolMissingError

MAX_CASES = 10


@dataclass(frozen=True)
class SchemaReport:
    ok: bool
    tables: dict[str, dict[str, Any]]

    def failures(self) -> list[str]:
        return [name for name, t in self.tables.items() if not t["ok"]]


def _pandera() -> Any:
    try:
        import pandera.pandas as pa
    except ImportError as exc:
        raise ToolMissingError("tool_missing: pandera") from exc
    return pa


def build_schema(rule: TableSchema) -> Any:
    """The pandera schema for one table of the criteria."""
    pa = _pandera()
    finite = pa.Check(lambda s: np.isfinite(s), element_wise=False, name="finite")
    columns = {TIME: pa.Column(float, checks=[finite], nullable=False, unique=True)}
    for signal in rule.signals:
        columns[signal] = pa.Column(float, checks=[finite], nullable=False)
    frame_checks = [
        pa.Check(lambda df: bool(df[TIME].is_monotonic_increasing), name="time_increasing"),
        pa.Check(lambda df: len(df) >= rule.min_rows, name=f"min_rows_{rule.min_rows}"),
    ]
    if rule.max_dt is not None:
        frame_checks.append(
            pa.Check(lambda df: _max_gap(df) <= rule.max_dt, name=f"max_dt_{rule.max_dt:g}s")
        )
    return pa.DataFrameSchema(columns, checks=frame_checks, strict=False, coerce=False)


def _max_gap(frame: pd.DataFrame) -> float:
    times = frame[TIME].to_numpy(dtype=float)
    return float(np.max(np.diff(times))) if times.size > 1 else 0.0


def check_schemas(data: DataSet, rules: tuple[TableSchema, ...]) -> SchemaReport:
    tables = {rule.table: _check_table(data, rule) for rule in rules}
    return SchemaReport(all(t["ok"] for t in tables.values()), tables)


def _check_table(data: DataSet, rule: TableSchema) -> dict[str, Any]:
    pa = _pandera()
    frame = data.tables.get(rule.table)
    if frame is None:
        return {"ok": False, "rows": 0, "cases": [f"table {rule.table!r} not in data"]}
    info: dict[str, Any] = {"rows": len(frame), "max_gap_s": _max_gap(frame)}
    try:
        build_schema(rule).validate(frame, lazy=True)
    except pa.errors.SchemaErrors as exc:
        return info | {"ok": False, "cases": _cases(exc.failure_cases)}
    return info | {"ok": True, "cases": []}


def _cases(failures: pd.DataFrame) -> list[str]:
    cases = []
    for row in failures.head(MAX_CASES).itertuples(index=False):
        where = f" at row {row.index}" if pd.notna(row.index) else ""
        column = f"{row.column}: " if pd.notna(row.column) else ""
        cases.append(f"{column}{row.check}{where} (got {row.failure_case!r})")
    extra = len(failures) - MAX_CASES
    if extra > 0:
        cases.append(f"... and {extra} more")
    return cases
