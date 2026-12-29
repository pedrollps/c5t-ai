"""The human-writing check: fails a draft, line by line, when AI tells pass its genre's limits."""

from __future__ import annotations

from c5t.verification.packs.writing.human import rates, tools
from c5t.verification.packs.writing.human.profile import Profile
from c5t.verification.packs.writing.human.tools import Finding
from c5t.verification.packs.writing.inputs import result
from c5t.verification.packs.writing.result import CheckResult, Status


def _findings(found: list[Finding], words: int, p: Profile) -> tuple[list[str], list[str]]:
    per = rates.per_thousand(found, words)
    problems, advice = [], []
    for f in found:
        line = f"line {f.line}: {f.rule}: {f.message}"
        if f.rule in p.limits:
            if per[f.rule] > p.limits[f.rule]:
                problems.append(f"{line} ({per[f.rule]} per 1,000 words; limit {p.limits[f.rule]})")
        elif f.level in p.advice_levels:
            advice.append(line)
        else:
            problems.append(line)
    return problems, advice


def _measures(missed: dict[str, float], measured: dict[str, float], p: Profile) -> list[str]:
    out = [
        f"{k} = {v}: the sentences are too even (limit {p.dslop_metrics.get(k)})"
        for k, v in sorted(missed.items())
    ]
    if p.calibrated:
        out += [
            f"{k} = {measured[k]}: outside the measured range {lo} to {hi}"
            for k, (lo, hi) in sorted(p.ranges.items())
            if k in measured and not lo <= measured[k] <= hi
        ]
    return out


def _fiction(text: str, p: Profile) -> list[str]:
    if p.genre != "fiction":
        return []
    most = p.fiction.get("quotes_per_section", 1)
    out = [
        f"line {start}: {n} quoted passages in one section (at most {most})"
        for start, n in rates.quotes_per_section(text)
        if n > most
    ]
    run = p.fiction.get("dossier_run", 3)
    return out + [
        f"line {n}: {run} sentences in a row open with 'He was / She had'; show them acting"
        for n in rates.sheet_runs(text, run)
    ]


def _verdict(problems: list[str], p: Profile, used: dict) -> tuple[Status, str]:
    if problems:
        return (
            Status.FAIL,
            f"{len(problems)} AI tells past the {p.genre} limits; first: {problems[0]}",
        )
    if not p.calibrated:
        return (
            Status.INDETERMINATE,
            "no known tells, but the limits aren't measured from the owner's prose yet",
        )
    if p.calibration.get("tools") != used:
        return Status.INDETERMINATE, f"tool versions changed since calibration ({used})"
    return Status.PASS, f"no known tells past the {p.genre} limits (not a verdict on quality)"


def check(text: str, p: Profile) -> CheckResult:
    measured = tools.measures(text)
    hits, missed = tools.dslop(text, p.dslop_patterns, p.dslop_metrics)
    found = sorted(tools.vale(text, p.vale_styles) + hits)
    words = int(measured["words"])
    problems, advice = _findings(found, words, p)
    problems += _measures(missed, measured, p) + _fiction(text, p)
    used = tools.versions()
    about = p.calibration.get("about", "not calibrated")
    evidence = {
        "genre": p.genre,
        "profile": p.source,
        "calibrated": p.calibrated,
        "measures": measured,
        "per_1000_words": rates.per_thousand(found, words),
        "advice": advice,
        "problems": problems,
        "tools": used,
        "reference": f"{p.genre} profile, {about}",
    }
    status, reason = _verdict(problems, p, used)
    return result(status, len(problems), reason, evidence, "tells")
