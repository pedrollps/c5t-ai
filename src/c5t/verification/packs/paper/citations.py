"""Deterministic checks for the ``# EQ:`` traceability convention.

ADR-0033 fixes two accepted reference shapes:

* ``# EQ: sources.toml#<id>`` — an id already present in the ledger (source or
  approved equation);
* ``# EQ: file.tex#<label>`` — a LaTeX label present in the named file.

A reference to an absent id or label is a failure. This module only checks the
references; it never reads a PDF, calls a model or approves a source.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .sources import SourceStore

__all__ = ["CitationIssue", "check_eq", "check_eq_ledger"]

_MARKER = re.compile(r"#\s*EQ:\s*([^\s]+)")


@dataclass(frozen=True)
class CitationIssue:
    """One unresolved ``# EQ:`` reference."""

    reference: str
    line: int
    reason: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.reference}: {self.reason}"


def _source_or_equation(reference: str, source_ids: set[str], equation_ids: set[str]) -> str:
    target = reference.split("#", 1)[1]
    if target in equation_ids or target in source_ids:
        return ""
    return f"unknown ledger id {target!r}"


def _tex_label(reference: str, tex_labels: Mapping[str, Iterable[str]]) -> str:
    if "#" not in reference:
        return "expected sources.toml#<id> or file.tex#<label>"
    filename, label = reference.rsplit("#", 1)
    labels = tex_labels.get(filename)
    if labels is None:
        return f"unknown TeX file {filename!r}"
    if label not in set(labels):
        return f"unknown label {label!r} in {filename!r}"
    return ""


def check_eq(
    text: str,
    *,
    source_ids: Iterable[str] = (),
    equation_ids: Iterable[str] = (),
    tex_labels: Mapping[str, Iterable[str]] | None = None,
) -> tuple[CitationIssue, ...]:
    """Return every unresolved ``# EQ:`` reference in ``text`` in source order."""
    sources = set(source_ids)
    equations = set(equation_ids)
    labels = tex_labels or {}
    issues: list[CitationIssue] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in _MARKER.finditer(line):
            reference = match.group(1)
            if reference.startswith("sources.toml#"):
                reason = _source_or_equation(reference, sources, equations)
            else:
                reason = _tex_label(reference, labels)
            if reason:
                issues.append(CitationIssue(reference, number, reason))
    return tuple(issues)


def check_eq_ledger(text: str, store: SourceStore) -> tuple[CitationIssue, ...]:
    """:func:`check_eq` against the ids actually recorded in ``store``'s ledger.

    An equation counts only while its source is recorded too. ``file.tex#<label>``
    references cannot be resolved from the ledger, so they are reported as unknown.

    Raises:
        SourceStoreError: The ledger is malformed, has duplicate ids or does not
            match its manifest. A missing ledger is empty: every reference fails.
    """
    source_ids = store.ids()
    return check_eq(
        text,
        source_ids=source_ids,
        equation_ids={r.id for r in store.read_equations() if r.source in source_ids},
    )
