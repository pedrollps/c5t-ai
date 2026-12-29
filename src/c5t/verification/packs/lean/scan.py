"""Finds what a proof file must not contain: sorry, new axioms, escape hatches, foreign imports.

Strings and comments are blanked first, so a word in a comment doesn't count. The list
is strict on purpose (plan section 7: no sorry/admit/axiom; proofs only by the kernel):
metaprogramming, new notation and new instances are refused too, because they could
change what a locked statement means without changing its text.
"""

from __future__ import annotations

import re

from . import leansource

FORBIDDEN_WORDS = (
    "sorry",
    "admit",
    "axiom",
    "unsafe",
    "implemented_by",
    "extern",
    "native_decide",
    "opaque",
    "elab",
    "macro",
    "macro_rules",
    "syntax",
    "notation",
    "infix",
    "infixl",
    "infixr",
    "prefix",
    "postfix",
    "instance",
    "run_cmd",
    "run_tac",
    "run_elab",
    "initialize",
    "builtin_initialize",
)
FORBIDDEN_TEXT = ("#eval", "#exit", "debug.", "set_option maxRecDepth")
ALLOWED_IMPORT_ROOTS = ("Mathlib", "C5tProofs")
WORD_RE = re.compile(r"(?<![\w.'])(" + "|".join(FORBIDDEN_WORDS) + r")(?![\w'])")


def problems(src: str) -> list[str]:
    """Every forbidden word, text or import in the source, as readable findings."""
    code = leansource.strip(src, blank_strings=True)
    found = []
    for lineno, line in enumerate(code.splitlines(), start=1):
        found += [f"line {lineno}: forbidden word {m.group(1)!r}" for m in WORD_RE.finditer(line)]
        found += [f"line {lineno}: forbidden text {t!r}" for t in FORBIDDEN_TEXT if t in line]
    for module in leansource.imports(src):
        if module.split(".", 1)[0] not in ALLOWED_IMPORT_ROOTS:
            found.append(f"import {module!r} is not Mathlib or C5tProofs")
    return found
