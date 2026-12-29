"""Turns an error message and a diff into stable fingerprints: error_fp and diff_sha256.

Two runs that fail the same way get the same error_fp even when line numbers, addresses,
temp paths or timings differ; the same change gets the same diff_sha256 whatever the line
endings, trailing spaces or git index lines. Both are hex, so lookup's dead-end key finds them.
"""

from __future__ import annotations

import re

from c5t.core.hashing import sha256_text

FP_LEN = 16
_RULES = (
    (re.compile(r"0x[0-9a-f]+"), "<addr>"),
    (re.compile(r"(?:[a-z]:)?(?:[\\/][\w.\-~]+)+[\\/]?"), "<path>"),
    (re.compile(r"\b\d+(?:\.\d+)?(?:e[-+]?\d+)?\b"), "<n>"),
    (re.compile(r"\b[0-9a-f]{7,64}\b"), "<hex>"),
    (re.compile(r"\s+"), " "),
)
_DIFF_NOISE = re.compile(r"^(index [0-9a-f]+\.\.[0-9a-f]+.*|diff --git .*)$")


def normalize_error(text: str) -> str:
    out = text.strip().lower()
    for rule, repl in _RULES:
        out = rule.sub(repl, out)
    return out.strip()


def error_fp(text: str) -> str:
    """Short hex fingerprint of an error message; empty text gives an error."""
    norm = normalize_error(text)
    if not norm:
        raise ValueError("empty error text has no fingerprint")
    return sha256_text(norm)[:FP_LEN]


def normalize_diff(diff: str) -> str:
    lines = diff.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    kept = [ln.rstrip() for ln in lines if not _DIFF_NOISE.match(ln.strip())]
    return "\n".join(kept).strip("\n")


def diff_sha256(diff: str) -> str:
    norm = normalize_diff(diff)
    if not norm:
        raise ValueError("empty diff has no fingerprint")
    return sha256_text(norm)
