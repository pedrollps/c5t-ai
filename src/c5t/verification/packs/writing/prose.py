"""Runs Vale on the plain text of each body section and reads its alerts."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from c5t.verification.packs.writing.result import BadInputError, ToolMissingError
from c5t.verification.packs.writing.scan import prose_only
from c5t.verification.packs.writing.style import Style

LEVELS = {"suggestion": 0, "warning": 1, "error": 2}
_INLINE_MATH_RE = re.compile(r"(?<!\\)\$[^$]*\$")
_COMMAND_RE = re.compile(r"\\[A-Za-z]+\*?|\\.")


@dataclass(frozen=True)
class Alert:
    file: str
    line: int
    check: str
    severity: str
    message: str


def plain_text(tex: str, style: Style) -> str:
    """What a reader reads: no math, no commands, no braces. Line numbers are kept."""
    text = prose_only(tex, style.checks.ignore_macro_args)
    text = _INLINE_MATH_RE.sub(lambda m: " " * len(m.group(0)), text)
    text = _COMMAND_RE.sub(" ", text)
    return text.replace("{", " ").replace("}", " ").replace("~", " ")


def styles_path() -> Path:
    return Path(str(resources.files("c5t.verification.packs.writing").joinpath("vale")))


def vale_ini(style: Style) -> str:
    return "\n".join(
        [
            f"StylesPath = {styles_path().as_posix()}",
            f"MinAlertLevel = {style.prose.min_alert_level}",
            "",
            "[*.txt]",
            f"BasedOnStyles = {', '.join(style.prose.vale_styles)}",
            "",
        ]
    )


def _alerts(stdout: str) -> list[Alert]:
    try:
        data = json.loads(stdout or "{}")
    except json.JSONDecodeError as exc:
        raise BadInputError(f"Vale output is not JSON: {exc}") from exc
    found = [
        Alert(
            Path(path).name,
            int(a.get("Line", 0)),
            str(a.get("Check", "")),
            str(a.get("Severity", "")),
            str(a.get("Message", "")),
        )
        for path, items in sorted(data.items())
        for a in items
    ]
    return sorted(found, key=lambda a: (a.file, a.line, a.check))


def run_vale(texts: dict[str, str], style: Style) -> tuple[list[Alert], str]:
    """Vale on each text (name -> plain text). Returns alerts and Vale's version line."""
    exe = shutil.which(style.prose.vale_command)
    if exe is None:
        raise ToolMissingError(style.prose.vale_command)
    with tempfile.TemporaryDirectory(prefix="c5t-vale-") as tmp:
        folder = Path(tmp)
        (folder / ".vale.ini").write_text(vale_ini(style), encoding="utf-8", newline="\n")
        names = []
        for name, text in sorted(texts.items()):
            (folder / f"{name}.txt").write_text(text, encoding="utf-8", newline="\n")
            names.append(f"{name}.txt")
        version = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        ).stdout.strip()
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--config", str(folder / ".vale.ini"), "--output=JSON", *names],
            cwd=folder,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=120,
        )
    if proc.returncode not in (0, 1):
        raise BadInputError(f"Vale exit {proc.returncode}: {proc.stderr.strip()[:300]}")
    return _alerts(proc.stdout), version
