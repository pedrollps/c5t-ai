"""Compare the archived Silverbox run 2 initialization with the locked training CSV."""

import argparse
import csv
import json
import math
from pathlib import Path

from c5t.verification.checkrun.protocol import fingerprint

LOCK = "cb9b7b5fe2d24d4589637b30a98517ee7beffbd551eeb6810fbc02dd17a31c17"
ARCHIVED = (0.0364508524556, -46.718897890391744)


def audit(train, dt):
    with train.open(newline="") as stream:
        rows = csv.DictReader(stream)
        y0, y1 = float(next(rows)["y"]), float(next(rows)["y"])
    dy0 = (y1 - y0) / dt
    return {
        "training_sha256": fingerprint(train),
        "dt": dt,
        "y0": y0,
        "dy0": dy0,
        "archived_y0": ARCHIVED[0],
        "archived_dy0": ARCHIVED[1],
        "difference": [y0 - ARCHIVED[0], dy0 - ARCHIVED[1]],
        "matches": y0 == ARCHIVED[0] and math.isclose(dy0, ARCHIVED[1], rel_tol=1e-9),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    root = parser.parse_args().folder
    row = audit(
        root / "train" / "train.csv", float(json.loads((root / "meta.json").read_text())["Ts"])
    )
    row["same_archive"] = row["training_sha256"] == LOCK
    print(json.dumps(row, allow_nan=False))
    return 0 if row["matches"] and row["same_archive"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
