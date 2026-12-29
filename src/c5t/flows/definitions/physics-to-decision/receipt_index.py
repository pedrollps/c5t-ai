"""Copies each option's check result to the meeting's receipt ids; it decides nothing."""

import json
import sys
import tomllib
from pathlib import Path


def main(result: str, ids: str, out: str) -> int:
    rows = json.loads(Path(result).read_text("utf-8"))["evidence"]["options"]
    names = tomllib.loads(Path(ids).read_text("utf-8"))
    index = {
        names[str(r["option"])]: "PASS" if r["meets"] else "FAIL"
        for r in rows
        if str(r["option"]) in names
    }
    if len(index) != len(names):
        print(json.dumps({"status": "ERROR", "reason": "an option has no check result"}))
        return 0
    Path(out).write_text(json.dumps(index, sort_keys=True), "utf-8", newline="\n")
    print(
        json.dumps(
            {"status": "OK", "reason": f"{len(index)} receipts carried over", "index": index}
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
