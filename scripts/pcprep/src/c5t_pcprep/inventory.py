"""Read-only PC check: which checklist programs and Python packages are there, with versions."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path

# On Windows, never run a program that merely sits in the current folder.
os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "1")
TIMEOUT_S = 10
PACKAGE_PROBE = (
    "import json, sys\n"
    "from importlib.metadata import PackageNotFoundError, version\n"
    "out = {}\n"
    "for name in sys.argv[1:]:\n"
    "    try:\n"
    "        out[name] = version(name)\n"
    "    except PackageNotFoundError:\n"
    "        out[name] = None\n"
    "print(json.dumps(out))\n"
)


@dataclass(frozen=True)
class Row:
    name: str
    approval: str
    section: str
    state: str  # "found", "missing", "partly" or "look"
    detail: str


def load_items(path: Path | None = None) -> list[dict]:
    """The checklist's things, from items.toml (or another file with the same shape)."""
    text = (
        path.read_text("utf-8")
        if path
        else resources.files(__package__).joinpath("items.toml").read_text("utf-8")
    )
    return list(tomllib.loads(text)["item"])


def _first_line(args: list[str]) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - program found on PATH, fixed arguments
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "found, but it did not answer"
    lines = (done.stdout or done.stderr).strip().splitlines()
    return lines[0][:120] if lines else "found"


def too_old(line: str, minimum: str) -> bool:
    """True when the first x.y version in `line` is below `minimum` (unknown counts as fine)."""
    got = re.search(r"(\d+)\.(\d+)", line)
    want = tuple(int(n) for n in minimum.split(".")[:2])
    return bool(got) and (int(got[1]), int(got[2])) < want


def _program(item: dict) -> tuple[str, str]:
    for name in item["programs"]:
        exe = shutil.which(name)
        if not exe:
            continue
        if not item.get("version"):
            return "found", exe
        line = _first_line([exe, *item["version"]])
        if item.get("min") and too_old(line, item["min"]):
            return "missing", f"{line} is older than {item['min']} ({exe})"
        return "found", f"{line} ({exe})"
    return "missing", "not on PATH: " + ", ".join(item["programs"])


def package_versions(python: str, names: list[str]) -> dict[str, str | None]:
    """Versions of `names` as the given Python sees them (None if not installed)."""
    try:
        done = subprocess.run(  # noqa: S603 - the Python the user named, fixed script
            [python, "-I", "-c", PACKAGE_PROBE, *names],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S * 3,
            check=False,
        )
        return dict(json.loads(done.stdout))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return dict.fromkeys(names)


def _package(item: dict, found: dict[str, str | None]) -> tuple[str, str]:
    have = {n: found.get(n) for n in item["packages"]}
    parts = [f"{n} {v}" if v else f"{n} missing" for n, v in have.items()]
    count = sum(1 for v in have.values() if v)
    state = "found" if count == len(have) else "missing" if count == 0 else "partly"
    return state, ", ".join(parts)


def check(items: list[dict], python: str | None = None) -> list[Row]:
    """One row per thing. Changes nothing on the PC."""
    names = [n for item in items if item["kind"] == "package" for n in item["packages"]]
    found = package_versions(python or sys.executable, names) if names else {}
    rows = []
    for item in items:
        if item["kind"] == "program":
            state, detail = _program(item)
        elif item["kind"] == "package":
            state, detail = _package(item, found)
        else:
            state, detail = "look", item.get("note", "check by hand")
        rows.append(Row(item["name"], item["approval"], item["section"], state, detail))
    return rows


def as_json(rows: list[Row]) -> list[dict]:
    return [asdict(row) for row in rows]
