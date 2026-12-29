"""Writes a trace and its worst point as a Rerun recording (.rrd) the gallery opens in Rerun."""

from __future__ import annotations

from pathlib import Path

from .worst import Worst


class RerunMissingError(RuntimeError):
    """rerun-sdk is not installed, so only the JSON summary can be written."""


def _numeric(rows: list[dict], column: str) -> list[float] | None:
    try:
        return [float(r[column]) for r in rows]
    except ValueError:
        values = sorted({r[column].strip() for r in rows})
        index = {v: i for i, v in enumerate(values)}
        return [float(index[r[column].strip()]) for r in rows] if len(values) <= 8 else None


def write(rows: list[dict], worst: Worst, out: Path, name: str) -> list[str]:
    """Save each column as a series over t, mark the worst point; return the columns written."""
    try:
        import rerun as rr
    except ImportError as exc:
        raise RerunMissingError("rerun-sdk is not installed") from exc
    rec = rr.RecordingStream("c5t-trace", recording_id=name)
    rec.save(out)
    times = [float(r["t"]) for r in rows]
    written = []
    for column in (c for c in rows[0] if c != "t"):
        values = _numeric(rows, column)
        if values is None:
            continue
        rec.send_columns(
            f"trace/{column}",
            indexes=[rr.TimeColumn("t", duration=times)],
            columns=rr.Scalars.columns(scalars=values),
        )
        written.append(column)
    if worst.t is not None:
        rec.set_time("t", duration=worst.t)
        level = "ERROR" if (worst.margin or 0) < 0 else "INFO"
        rec.log("worst", rr.TextLog(worst.label, level=level))
        rec.log("trace/worst_margin", rr.Scalars(worst.margin))
    rec.flush()
    return written
