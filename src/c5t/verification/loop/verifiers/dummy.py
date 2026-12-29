"""Fake verifier: it reads a measurement and prints it. It never decides a verdict.

Controlled by argv (and ``C5T_ARTIFACT_ROOT`` for reads/writes):

    --artifact NAME   read {"value", "unit"} from $C5T_ARTIFACT_ROOT/NAME
    --value N         override the value
    --unit U          override the unit
    --json TEXT       print TEXT verbatim instead of the JSON object
    --rc N            exit with code N
    --sleep S         sleep S seconds (timeout tests)
    --child-marker P  spawn a grandchild that writes P after 2s (orphan tests)
    --dump-env P      write the received environment to P as JSON
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import cast


def _number(text: object) -> object:
    """Coerce a CLI/artifact scalar to a number so JSON matches the artifact type."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return text
    if not isinstance(text, str):
        return text
    try:
        return float(text)
    except ValueError:
        return text


def _args(argv: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    index = 0
    while index < len(argv):
        token = argv[index]
        if not token.startswith("--"):
            index += 1
            continue
        value = argv[index + 1] if index + 1 < len(argv) else ""
        parsed[token[2:]] = value
        index += 2
    return parsed


def _artifact_root() -> Path:
    return Path(os.environ.get("C5T_ARTIFACT_ROOT", "."))


def _read_artifact(name: str) -> dict[str, object]:
    try:
        data = json.loads((_artifact_root() / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return cast(dict[str, object], data) if isinstance(data, dict) else {}


def _spawn_marker(path: str) -> None:
    code = (
        "import pathlib,time;"
        "time.sleep(2);"
        "pathlib.Path(" + repr(path) + ").write_text('alive', encoding='utf-8')"
    )
    subprocess.Popen(  # noqa: S603 - standalone fixture runs its own interpreter
        [sys.executable, "-P", "-c", code],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main(argv: list[str] | None = None) -> int:
    options = _args(list(sys.argv[1:] if argv is None else argv))
    if "dump-env" in options:
        Path(options["dump-env"]).write_text(json.dumps(dict(os.environ)), encoding="utf-8")
    if "child-marker" in options:
        _spawn_marker(options["child-marker"])
    if "sleep" in options:
        time.sleep(float(options["sleep"]))
    if "json" in options:
        print(options["json"])
    else:
        artifact = _read_artifact(options.get("artifact", "metric.json"))
        value = _number(options.get("value", artifact.get("value")))
        unit = options.get("unit", artifact.get("unit"))
        print(json.dumps({"value": value, "unit": unit}))
    return int(options.get("rc", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
