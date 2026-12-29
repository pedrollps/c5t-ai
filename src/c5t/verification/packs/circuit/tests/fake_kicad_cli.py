"""Stand-in for kicad-cli: copies FAKE_DRC_REPORT to --output; exits 5 when it has errors."""

import json
import os
import shutil
import sys

args = sys.argv[1:]
out = args[args.index("--output") + 1]
report = os.environ["FAKE_DRC_REPORT"]
shutil.copy(report, out)
with open(report, encoding="utf-8") as fh:
    data = json.load(fh)
has_error = any(
    i.get("severity") == "error"
    for k in ("violations", "unconnected_items")
    for i in data.get(k, [])
)
with open(out + ".argv", "w", encoding="utf-8") as fh:
    fh.write(" ".join(args))
sys.exit(5 if has_error else 0)
