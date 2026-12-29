"""Checks a .tex against the style contract: class, packages, metadata, sections, annex, figures."""

from __future__ import annotations

import re

from c5t.verification.packs.writing.latex import escape, macro_args, strip_comments
from c5t.verification.packs.writing.style import Style

_CLASS_RE = re.compile(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]*)\}")
_PACKAGE_RE = re.compile(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]*)\}")
_FLOAT_RE = re.compile(r"\\begin\{(figure|table)\*?\}(.*?)\\end\{\1\*?\}", re.DOTALL)
_REVISION_RE = re.compile(r"\\newcommand\{\\reportrevision\}\{([^}]*)\}")


def _options(text: str | None) -> tuple[str, ...]:
    return tuple(sorted(o.strip() for o in (text or "").split(",") if o.strip()))


def packages(tex: str) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for options, names in _PACKAGE_RE.findall(strip_comments(tex)):
        for name in names.split(","):
            found[name.strip()] = _options(options)
    return found


def _class_problems(tex: str, style: Style) -> list[str]:
    match = _CLASS_RE.search(tex)
    if match is None:
        return ["no \\documentclass"]
    problems = []
    if match.group(2) != style.document.doc_class:
        problems.append(f"document class {match.group(2)}, style wants {style.document.doc_class}")
    if _options(match.group(1)) != _options(",".join(style.document.options)):
        problems.append(f"class options [{match.group(1) or ''}] differ from the style")
    return problems


def _package_problems(tex: str, style: Style) -> list[str]:
    have = packages(tex)
    problems = []
    for package in style.document.packages:
        if package.name not in have:
            problems.append(f"package {package.name} missing")
        elif have[package.name] != _options(package.options):
            problems.append(f"package {package.name} options differ from the style")
    return problems


def _metadata_problems(tex: str, style: Style) -> list[str]:
    problems = []
    for key in style.required_metadata:
        values = _REVISION_RE.findall(tex) if key == "revision" else macro_args(tex, key)
        if not any(v.strip() for v in values):
            problems.append(f"metadata {key} missing")
    return problems


def section_titles(tex: str) -> list[str]:
    return [t.strip() for t in macro_args(strip_comments(tex), "section")]


def _section_problems(tex: str, style: Style) -> list[str]:
    titles = iter(section_titles(tex))
    missing = [s for s in style.sections if escape(s) not in titles]
    return [f"section {s!r} missing or out of order" for s in missing]


def _annex_problems(tex: str, style: Style) -> list[str]:
    if not style.annex_required:
        return []
    caption = rf"\caption*{{{escape(style.annex.caption)}}}"
    return [] if caption in tex else [f"annex with caption {style.annex.caption!r} missing"]


def _float_problems(tex: str, style: Style) -> list[str]:
    problems = []
    counts = {"figure": 0, "table": 0}
    for match in _FLOAT_RE.finditer(strip_comments(tex)):
        kind, body = match.group(1), match.group(2)
        counts[kind] += 1
        number = counts[kind]
        if style.require_caption and "\\caption" not in body:
            problems.append(f"{kind} {number} has no caption")
        if style.require_label and "\\label" not in body:
            problems.append(f"{kind} {number} has no label")
    return problems


def contract_problems(tex: str, style: Style) -> list[str]:
    """Every way the document breaks the style contract. Empty list = meets it."""
    problems: list[str] = []
    for rule in (
        _class_problems,
        _package_problems,
        _metadata_problems,
        _section_problems,
        _annex_problems,
        _float_problems,
    ):
        problems += rule(tex, style)
    return problems
