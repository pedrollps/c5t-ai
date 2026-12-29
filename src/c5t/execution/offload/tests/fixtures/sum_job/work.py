"""Practice job script: sums the x column of the inputs into result.json (invented stand-in)."""

import csv
import json
import os
from pathlib import Path

root = Path(os.environ.get("C5T_KAGGLE_ROOT", "/kaggle"))
rows = list(csv.DictReader(next((root / "input").rglob("numbers.csv")).open()))
total = sum(float(r["x"]) for r in rows)
if total < 0:
    raise SystemExit(3)
(root / "working" / "result.json").write_text(json.dumps({"sum": total, "rows": len(rows)}))
