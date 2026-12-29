"""Measures the owner's texts with the same tools; writes a profile that their writing passes."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime
from pathlib import Path

from c5t.verification.packs.writing.human import rates, tools
from c5t.verification.packs.writing.human.profile import Profile
from c5t.verification.packs.writing.result import BadInputError

READ_ALL = (
    1e6  # dslop prints a measure only when it misses its limit, so ask with a limit nothing meets
)


def _up(x: float) -> float:
    return math.ceil(x * 2) / 2


def measure(text: str, p: Profile) -> dict:
    metrics = {k: READ_ALL for k, v in p.dslop_metrics.items() if not isinstance(v, bool)}
    hits, values = tools.dslop(text, p.dslop_patterns, metrics)
    found = tools.vale(text, p.vale_styles) + hits
    m = tools.measures(text)
    return {"measures": m, "values": values, "rates": rates.per_thousand(found, int(m["words"]))}


def _rule_limits(runs: list[dict], p: Profile, margin: float) -> dict[str, float]:
    out = dict(p.limits)
    for rule in {r for run in runs for r in run["rates"]}:
        his = max(run["rates"].get(rule, 0.0) for run in runs)
        out[rule] = max(out.get(rule, 0.0), _up(his * (1 + margin)))
    return out


def _metric_limits(runs: list[dict], p: Profile, margin: float) -> dict:
    metrics = dict(p.dslop_metrics)
    for k in [k for k, v in metrics.items() if not isinstance(v, bool)]:
        low = min(run["values"][k] for run in runs if k in run["values"])
        metrics[k] = round(low - margin * max(abs(low), 0.1), 3)
    return metrics


def _ranges(runs: list[dict], margin: float) -> dict[str, tuple[float, float]]:
    out = {}
    for k in ("avg_sentence_length", "long_words_per_100"):
        vals = [run["measures"][k] for run in runs]
        out[k] = (round(min(vals) * (1 - margin), 2), round(max(vals) * (1 + margin), 2))
    return out


def limits(runs: list[dict], p: Profile, margin: float) -> tuple[dict, dict, dict]:
    """Their worst rate per rule plus margin; their lowest evenness minus it; ranges widened."""
    return _rule_limits(runs, p, margin), _metric_limits(runs, p, margin), _ranges(runs, margin)


def _toml_value(v: object) -> str:
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return f'"{v}"' if isinstance(v, str) else repr(v)


def _table(name: str, d: dict) -> list[str]:
    return [f"[{name}]", *(f'"{k}" = {_toml_value(v)}' for k, v in sorted(d.items())), ""]


def calibrate(files: list[Path], p: Profile, out: Path, margin: float = 0.25) -> Path:
    if len(files) < 2:
        raise BadInputError("calibration needs at least two of the owner's texts")
    runs = [measure(f.read_text("utf-8"), p) for f in files]
    lim, metrics, ranges = limits(runs, p, margin)
    when = datetime.now(UTC).date().isoformat()
    head = [
        "# Made by `c5t-writing human calibrate`. Re-run it to change; don't edit by hand.",
        f'genre = "{p.genre}"',
        "calibrated = true",
        f"vale_styles = {_toml_value(p.vale_styles)}",
        f"advice_levels = {_toml_value(p.advice_levels)}",
        "",
    ]
    body = (
        _table("dslop.patterns", p.dslop_patterns)
        + _table("dslop.metrics", metrics)
        + _table("limits", lim)
        + _table("ranges", ranges)
        + (_table("fiction", p.fiction) if p.fiction else [])
    )
    files_t = {f.name: "sha256:" + hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    cal = [
        "[calibration]",
        f'about = "measured from {len(files)} of the owner\'s {p.genre} texts on {when}"',
        f"margin = {margin}",
        "",
        *_table("calibration.files", files_t),
        *_table("calibration.tools", tools.versions()),
    ]
    out.write_text("\n".join(head + body + cal), "utf-8", newline="\n")
    return out
