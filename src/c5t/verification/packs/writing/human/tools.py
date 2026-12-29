"""Runs the ready-made tools on one draft: Vale (AiTells and c5t styles), dslop, textstat."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from c5t.verification.packs.writing.prose import styles_path
from c5t.verification.packs.writing.result import BadInputError, ToolMissingError

DSLOP_HIT = re.compile(r"^\s*\S+?:(\d+):(\d+)\s+([a-z0-9-]+)\s*$")
DSLOP_METRIC = re.compile(r"^\s*\S+\s+([a-z0-9-]+)=(-?[0-9.]+)\s+\(threshold (-?[0-9.]+)\)")
DSLOP_FIX = re.compile(r"^\s+([a-z0-9-]+):\s+(.+)$")


@dataclass(frozen=True, order=True)
class Finding:
    line: int
    rule: str
    message: str
    level: str


def _exe(name: str, env: str) -> str:
    exe = os.environ.get(env) or shutil.which(name)
    if not exe:
        raise ToolMissingError(name)
    return exe


def _run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "NO_COLOR": "1"}
    return subprocess.run(  # noqa: S603 - fixed tool argv, no shell
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=120,
        env=env,
    )


def vale(text: str, styles: tuple[str, ...]) -> list[Finding]:
    exe = _exe("vale", "C5T_VALE")
    with tempfile.TemporaryDirectory(prefix="c5t-human-") as tmp:
        folder = Path(tmp)
        ini = (
            f"StylesPath = {styles_path().as_posix()}\nMinAlertLevel = suggestion\n\n"
            f"[*.txt]\nBasedOnStyles = {', '.join(styles)}\n"
        )
        (folder / ".vale.ini").write_text(ini, "utf-8", newline="\n")
        (folder / "draft.txt").write_text(text, "utf-8", newline="\n")
        done = _run(
            [exe, "--config", str(folder / ".vale.ini"), "--output=JSON", "draft.txt"], folder
        )
    if done.returncode not in (0, 1):
        raise BadInputError(f"Vale exit {done.returncode}: {done.stderr.strip()[:300]}")
    alerts = json.loads(done.stdout or "{}").get("draft.txt", [])
    return sorted(Finding(int(a["Line"]), a["Check"], a["Message"], a["Severity"]) for a in alerts)


def _dslop_toml(patterns: dict[str, bool], metrics: dict[str, float]) -> str:
    lines = [
        "[patterns]",
        *(f"{k} = {str(v).lower()}" for k, v in sorted(patterns.items())),
        "[metrics]",
    ]
    vals = (
        f"{k} = {str(v).lower() if isinstance(v, bool) else v}" for k, v in sorted(metrics.items())
    )
    return "\n".join([*lines, *vals]) + "\n"


def _same_limit(name: str, used: float, metrics: dict[str, float]) -> None:
    """dslop uses defaults when it can't read a setting; refuse rather than judge by them."""
    want = metrics.get(name)
    if (
        isinstance(want, (int, float))
        and not isinstance(want, bool)
        and abs(float(want) - used) > 0.006 * max(1, abs(want))
    ):
        raise BadInputError(
            f"dslop used limit {used} for {name}, not the profile's {want}: it ignored the settings"
        )


def _parse(stdout: str, metrics: dict[str, float]) -> tuple[list[Finding], dict[str, float]]:
    raw, found, fixes = [], {}, {}
    for line in stdout.splitlines():
        if m := DSLOP_HIT.match(line):
            raw.append((int(m.group(1)), m.group(3)))
        elif m := DSLOP_METRIC.match(line):
            _same_limit(m.group(1), float(m.group(3)), metrics)
            found[m.group(1)] = float(m.group(2))
        elif m := DSLOP_FIX.match(line):
            fixes[m.group(1)] = m.group(2)
    return [Finding(n, f"dslop.{rule}", fixes.get(rule, rule), "error") for n, rule in raw], found


def dslop(
    text: str, patterns: dict[str, bool], metrics: dict[str, float]
) -> tuple[list[Finding], dict[str, float]]:
    """dslop's hits and the measures it reports (only those that miss their limit)."""
    exe = _exe("dslop", "C5T_DSLOP")
    with tempfile.TemporaryDirectory(prefix="c5t-human-") as tmp:
        folder = Path(tmp)
        (folder / "dslop.toml").write_text(_dslop_toml(patterns, metrics), "utf-8", newline="\n")
        (folder / "draft.txt").write_text(text, "utf-8", newline="\n")
        done = _run([exe, "--config", str(folder / "dslop.toml"), "draft.txt"], folder)
    hits, found = _parse(done.stdout, metrics)
    if done.returncode not in (0, 1) or (done.returncode == 1 and not hits and not found):
        raise BadInputError(
            f"dslop exit {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"
        )
    return sorted(hits), found


def measures(text: str) -> dict[str, float]:
    try:
        import textstat
    except ImportError as exc:
        raise ToolMissingError("textstat") from exc
    words = textstat.lexicon_count(text)
    sentences = max(textstat.sentence_count(text), 1)
    # Readability scores are left out: textstat fetches a word list over the network for them.
    return {
        "words": words,
        "sentences": sentences,
        "avg_sentence_length": round(words / sentences, 2),
        "long_words_per_100": round(100 * textstat.long_word_count(text) / max(words, 1), 2),
    }


def versions() -> dict[str, str]:
    """Tool versions; a calibration only holds for the versions it was measured with."""
    out = {}
    try:
        done = _run([_exe("vale", "C5T_VALE"), "--version"], Path.cwd())
        out["vale"] = done.stdout.strip().split()[-1] if done.stdout.strip() else "unknown"
    except (ToolMissingError, OSError):
        out["vale"] = "missing"
    for name in ("dslop", "textstat"):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "missing"
    return out
