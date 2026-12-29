"""Errors of the decisions piece. Every refusal names the rule it enforces."""

from __future__ import annotations


class DecisionsError(ValueError):
    """Base class: bad input or a broken rule."""


class RuleError(DecisionsError):
    """A meeting rule is broken (round cap, reviewer is the author, missing citation...)."""


class RequirementError(DecisionsError):
    """A requirement write breaks DRAFT/LOCKED rules or its text is not valid."""
