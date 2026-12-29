"""The decoded data every check works on: one table per message, plus units."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:  # pandas loads only when a table is built (0.25 s, not at every import)
    import pandas as pd

TIME = "time"


@dataclass
class DataSet:
    """Tables keyed by message (or CSV table) name.

    Each table has a ``time`` column in seconds and one float column per signal.
    ``units`` maps every signal name to its unit string; ``files`` maps the names
    used in the check input (``log``, ``dbc``, ``csv``...) to the files read;
    ``notes`` holds decoder counts (unknown or bad frames) for the evidence.
    """

    tables: dict[str, pd.DataFrame]
    units: dict[str, str]
    files: dict[str, Path]
    source: str
    notes: dict[str, Any] = field(default_factory=dict)

    def table_of(self, signal: str) -> str:
        """Name of the table holding ``signal`` (first one, in name order)."""
        for name in sorted(self.tables):
            if signal in self.tables[name].columns and signal != TIME:
                return name
        raise KeyError(f"signal {signal!r} not found in data ({self.signals()})")

    def series(self, signal: str) -> tuple[np.ndarray, np.ndarray]:
        """Time and values of one signal, as float arrays."""
        frame = self.tables[self.table_of(signal)]
        return frame[TIME].to_numpy(dtype=float), frame[signal].to_numpy(dtype=float)

    def signals(self) -> list[str]:
        names = {c for t in self.tables.values() for c in t.columns if c != TIME}
        return sorted(names)

    def summary(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "tables": {n: len(t) for n, t in sorted(self.tables.items())},
            "units": dict(sorted(self.units.items())),
            "notes": self.notes,
        }


def frame_from_rows(rows: list[dict[str, float]], columns: list[str]) -> pd.DataFrame:
    """Build a float table with ``time`` first and the given signal columns."""
    import pandas as pd

    frame = pd.DataFrame(rows, columns=[TIME, *columns])
    return frame.astype("float64")
