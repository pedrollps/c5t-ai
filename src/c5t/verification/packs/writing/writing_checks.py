"""Runs the writing.* checks: numbers from receipts, no TODOs, locked equations, Vale prose."""

from __future__ import annotations

import tomllib

from c5t.verification.packs.writing.inputs import CheckInput, count_result
from c5t.verification.packs.writing.latex import macro_args
from c5t.verification.packs.writing.prose import LEVELS, plain_text, run_vale
from c5t.verification.packs.writing.report import receipt_value
from c5t.verification.packs.writing.result import BadInputError, CheckResult, RenderError
from c5t.verification.packs.writing.scan import equations, hand_numbers, markers, normalize_equation


def numbers(inp: CheckInput) -> CheckResult:
    r"""Every result number comes from a PASS receipt via \fromreceipt; none typed by hand."""
    style = inp.style()
    sources = inp.sources()
    problems: list[str] = []
    cited = 0
    rules = style.checks
    for section, body in sources.spec.sources():
        name = section.path.name
        problems += [
            f"{name}:{f.line}: number typed by hand: {f.text}"
            for f in hand_numbers(body, rules.ignore_macro_args, rules.allow_integers_below)
        ]
        for claim_id in macro_args(body, "fromreceipt"):
            cited += 1
            try:
                receipt_value(claim_id.strip(), sources.receipts)
            except RenderError as exc:
                problems.append(f"{name}: {exc}")
    evidence = {**inp.evidence(style), "numbers_from_receipts": cited}
    return count_result(problems, evidence, f"{cited} numbers, all from PASS receipts")


def unfinished(inp: CheckInput) -> CheckResult:
    """No TODO / FIXME / XXX / TBD or \\todo anywhere in the body, comments included."""
    style = inp.style()
    problems = [
        f"{section.path.name}:{f.line}: {f.text}"
        for section, body in inp.sources().spec.sources()
        for f in markers(body, style.checks.markers)
    ]
    return count_result(problems, inp.evidence(style), "no unfinished-work markers")


def _locked_equations(inp: CheckInput) -> tuple[dict[str, str], str]:
    path = inp.sources().spec.equations_path
    if path is None or not path.is_file():
        raise BadInputError("report spec needs an equations file")
    try:
        raw = tomllib.loads(path.read_text("utf-8"))["equations"]
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError) as exc:
        raise BadInputError(f"can't read equations: {exc}") from exc
    return {k: normalize_equation(str(v)) for k, v in raw.items()}, inp.lock(path)


def equation_lock(inp: CheckInput) -> CheckResult:
    """Every display equation carries ``% EQ: id`` and matches the locked equation of that id."""
    style = inp.style()
    locked, lock = _locked_equations(inp)
    problems: list[str] = []
    for section, body in inp.sources().spec.sources():
        for eq in equations(body):
            where = f"{section.path.name}:{eq.line}"
            if eq.anchor is None:
                if style.checks.require_equation_anchor:
                    problems.append(f"{where}: equation has no EQ anchor")
            elif eq.anchor not in locked:
                problems.append(f"{where}: EQ {eq.anchor} is not in the locked equations")
            elif normalize_equation(eq.body) != locked[eq.anchor]:
                problems.append(f"{where}: EQ {eq.anchor} differs from the locked equation")
    evidence = {**inp.evidence(style), "equations_lock": lock}
    return count_result(problems, evidence, "every equation matches its locked text", lock)


def prose(inp: CheckInput) -> CheckResult:
    """Vale on the body text. Alerts at the style's fail level or above give FAIL."""
    style = inp.style()
    texts = {
        f"{i:02d}-{s.path.stem}": plain_text(body, style)
        for i, (s, body) in enumerate(inp.sources().spec.sources(), start=1)
    }
    alerts, version = run_vale(texts, style)
    bar = LEVELS[style.prose.fail_level]
    failing = [a for a in alerts if LEVELS.get(a.severity, 0) >= bar]
    evidence = {
        **inp.evidence(style),
        "tool": {"name": "vale", "version": version, "licence": "MIT"},
        "advice": [f"{a.file}:{a.line} {a.check}: {a.message}" for a in alerts if a not in failing],
    }
    problems = [f"{a.file}:{a.line} {a.check}: {a.message}" for a in failing]
    return count_result(problems, evidence, f"no Vale alerts at {style.prose.fail_level} level")
