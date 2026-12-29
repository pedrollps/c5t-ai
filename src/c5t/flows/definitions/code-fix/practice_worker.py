"""Practice worker: hands in the bench's known fix as its diff, so the flow runs without a model."""

import json
import shutil
import sys
from pathlib import Path


def main(bench: str, bug: str, out: str) -> int:
    fix = Path(bench) / "fixes" / f"{bug}.diff"
    if not fix.is_file():
        print(json.dumps({"status": "ERROR", "reason": f"no practice fix for {bug}"}))
        return 0
    shutil.copy(fix, out)
    print(
        json.dumps({"status": "OK", "reason": f"practice worker handed in the known fix for {bug}"})
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
