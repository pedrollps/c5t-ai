"""Runs on Kaggle around the job's script: hashes inputs and outputs, writes c5t-manifest.json."""

import hashlib
import json
import os
import platform
import runpy
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(os.environ.get("C5T_KAGGLE_ROOT", "/kaggle"))
INPUT, WORKING = ROOT / "input", ROOT / "working"
SCRIPT = "@SCRIPT@"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def tree(folder, skip=()):
    if not folder.is_dir():
        return {}
    return {
        p.relative_to(folder).as_posix(): sha(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name not in skip
    }


def gpu():
    try:
        out = subprocess.run(  # Kaggle's own nvidia-smi, fixed argv
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],  # noqa: S607
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        return out.stdout.strip()
    except OSError:
        return "none"


def main():
    WORKING.mkdir(parents=True, exist_ok=True)
    started, error = time.time(), ""
    inputs = tree(INPUT)
    script = Path(__file__).with_name(SCRIPT)
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        if exc.code not in (None, 0):
            error = f"script exited with {exc.code}"
    except Exception:  # the manifest must still be written, with the error in it
        error = traceback.format_exc()[-2000:]
    manifest = {
        "script": SCRIPT,
        "script_sha256": sha(script),
        "inputs": inputs,
        "outputs": tree(WORKING, skip=("c5t-manifest.json",)),
        "error": error,
        "seconds": round(time.time() - started, 1),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "gpu": gpu(),
    }
    (WORKING / "c5t-manifest.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True), newline="\n"
    )
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
