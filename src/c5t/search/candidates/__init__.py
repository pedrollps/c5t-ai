"""Exploratory discovery for C5T; never a verifier oracle."""

from .candidates import (
    Candidate,
    CandidateError,
    dedupe,
    parse_candidates,
    to_json,
    to_toml,
    validate_candidates,
)

__all__ = [
    "Candidate",
    "CandidateError",
    "dedupe",
    "parse_candidates",
    "to_json",
    "to_toml",
    "validate_candidates",
]

__version__ = "0.1.0"
