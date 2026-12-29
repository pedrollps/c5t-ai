"""Audit a baseline folder and optionally seal the complete scoring evidence in a fresh ZIP."""

from __future__ import annotations

import argparse
import io
import json
import zipfile
from pathlib import Path

from c5t.core.hashing import sha256_bytes
from c5t.verification.checkrun.baseline import read_archive
from c5t.verification.checkrun.baseline_report import report


def _freeze(files: dict[str, bytes], summary: str, target: Path) -> None:
    payload = {**files, "RESULTS.md": summary.encode()}
    manifest = {name: sha256_bytes(data) for name, data in payload.items()}
    payload["SHA256.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as bundle:
        for name in sorted(payload):
            bundle.writestr(zipfile.ZipInfo(name), payload[name])
    with target.open("xb") as out:
        out.write(output.getvalue())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--freeze", type=Path)
    args = parser.parse_args(argv)
    try:
        files, rows, missing = read_archive(args.folder)
        summary = report(rows, missing)
        print(summary, end="")
        if missing:
            return 3
        if args.freeze:
            for name in ("common.md", "grade.py", "simrun.py", "setup.py"):
                key = f"tools/{name}"
                files[key] = (args.folder / key).read_bytes()
            _freeze(files, summary, args.freeze)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
