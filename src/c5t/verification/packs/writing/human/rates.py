"""Own counts no tool gives: findings per 1,000 words, quotes per section, character-sheet runs."""

from __future__ import annotations

import re
from collections import Counter

from c5t.verification.packs.writing.human.tools import Finding

SECTION = re.compile(r"^(?:#{1,6}\s|\*\s\*\s\*\s*$|-{3,}\s*$)", re.M)
QUOTE = re.compile(r"\u201c[^\u201d]{3,}\u201d|\"[^\"\n]{3,}\"")
SENTENCE = re.compile(r"[^.!?]+[.!?]")
SHEET = re.compile(r"^\s*(?:He|She|They|It)\s+(?:was|were|had|did|is|has)\b")


def per_thousand(findings: list[Finding], words: int) -> dict[str, float]:
    counts = Counter(f.rule for f in findings)
    return {rule: round(n * 1000 / max(words, 1), 2) for rule, n in sorted(counts.items())}


def quotes_per_section(text: str) -> list[tuple[int, int]]:
    """(line where the section starts, quoted passages in it) for every section."""
    starts = [0, *(m.start() for m in SECTION.finditer(text))]
    out = []
    for begin, end in zip(starts, [*starts[1:], len(text)], strict=True):
        part = text[begin:end]
        out.append((text.count("\n", 0, begin) + 1, len(QUOTE.findall(part))))
    return out


def sheet_runs(text: str, run: int) -> list[int]:
    """Lines where `run` or more sentences in a row open with 'He was / She had ...'."""
    hits, streak, first = [], 0, 0
    for m in SENTENCE.finditer(text):
        if SHEET.match(m.group()):
            streak += 1
            first = first if streak > 1 else text.count("\n", 0, m.start()) + 1
            if streak == run:
                hits.append(first)
        else:
            streak = 0
    return hits
