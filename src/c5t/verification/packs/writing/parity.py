"""Compares the look of two .tex files (class, packages, preamble, annex layout), not content."""

from __future__ import annotations

import re
from typing import Any

from c5t.verification.packs.writing.contract import _CLASS_RE, _options, packages
from c5t.verification.packs.writing.latex import macro_args, strip_comments

_SKIP_PREFIXES = (
    "\\documentclass",
    "\\usepackage",
    "\\title",
    "\\author",
    "\\date",
    "\\newcommand{\\reportrevision}",
)
_LONGTABLE_RE = re.compile(
    r"\\begin\{longtable\}\{(.*?)\}\n\\caption\*\{(.*?)\}\\\\\n"
    r"\\toprule\n(.*?) \\\\\n\\midrule",
    re.DOTALL,
)


def _preamble(tex: str) -> str:
    head, _, _ = strip_comments(tex).partition("\\begin{document}")
    return head


def _other_preamble(head: str) -> tuple[str, ...]:
    lines = (line.strip() for line in head.splitlines())
    return tuple(line for line in lines if line and not line.startswith(_SKIP_PREFIXES))


def fingerprint(tex: str, ignore_packages: tuple[str, ...] = ()) -> dict[str, Any]:
    """What makes the document look the way it does, as comparable values."""
    head = _preamble(tex)
    match = _CLASS_RE.search(head)
    annex = _LONGTABLE_RE.search(tex)
    return {
        "class": match.group(2) if match else None,
        "class_options": _options(match.group(1)) if match else (),
        "packages": tuple(
            sorted((n, o) for n, o in packages(head).items() if n not in ignore_packages)
        ),
        "preamble": _other_preamble(head),
        "maketitle": "\\maketitle" in tex,
        "annex_columns": annex.group(1) if annex else None,
        "annex_caption": annex.group(2) if annex else None,
        "annex_header": annex.group(3) if annex else None,
        "captions": tuple(sorted(set(macro_args(tex, "captionsetup")))),
    }


def _describe(key: str, old: Any, new: Any) -> str:
    if isinstance(old, tuple) and isinstance(new, tuple):
        gone = [x for x in old if x not in new]
        added = [x for x in new if x not in old]
        return f"{key}: removed {gone!r}, added {added!r}"
    return f"{key}: {old!r} -> {new!r}"


def differences(new: dict[str, Any], reference: dict[str, Any]) -> list[str]:
    return [
        _describe(key, reference[key], new.get(key))
        for key in sorted(reference)
        if new.get(key) != reference[key]
    ]
