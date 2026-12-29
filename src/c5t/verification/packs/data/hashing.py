"""Stable hashes for data files and decoded tables."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping

import numpy as np
import pandas as pd

from c5t.core.locked import sha256_file, tagged_bytes

sha256_bytes = tagged_bytes
__all__ = ["sha256_bytes", "sha256_file", "tables_hash"]


def tables_hash(tables: Mapping[str, pd.DataFrame]) -> str:
    """Hash of the decoded values, independent of the file format they came from.

    Tables are taken in name order, columns in name order, each column as
    little-endian float64 bytes. The same samples give the same hash whether they
    were read from a CAN log or a CSV file.
    """
    digest = hashlib.sha256()
    for name in sorted(tables):
        frame = tables[name]
        digest.update(f"table:{name}\n".encode())
        for column in sorted(frame.columns):
            values = np.ascontiguousarray(frame[column].to_numpy(dtype="<f8"))
            digest.update(f"column:{column}:{values.size}\n".encode())
            digest.update(values.tobytes())
    return "sha256:" + digest.hexdigest()
