"""Loads the claim registry (statements.toml) and computes each claim's statement hash.

The registry stands in for Base B: each claim names its proof file, its theorem, the
definitions the statement uses and the locked hash of that text. In c5t the locks come
from Base B and change only with the owner's signature.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import leansource
from .hashing import text_sha256
from .result import BadInputError

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_REGISTRY = PACKAGE_DIR / "statements.toml"
DEFAULT_PROJECT = PACKAGE_DIR / "proofs"
REQUIRED = ("id", "claim", "file", "theorem")


@dataclass(frozen=True)
class Claim:
    """One locked claim: what it says, where its proof is and the hash of its statement."""

    claim_id: str
    claim: str
    fixture: str
    file: str
    theorem: str
    defs: tuple[str, ...]
    limit: str
    lock: str


def _claim(entry: dict, where: str) -> Claim:
    missing = [k for k in REQUIRED if not isinstance(entry.get(k), str) or not entry[k]]
    if missing:
        raise BadInputError(f"{where}: missing or empty {', '.join(missing)}")
    defs = entry.get("defs", [])
    if not isinstance(defs, list) or not all(isinstance(d, str) for d in defs):
        raise BadInputError(f"{where}: defs must be a list of names")
    return Claim(
        claim_id=entry["id"],
        claim=entry["claim"],
        fixture=str(entry.get("fixture", "")),
        file=entry["file"],
        theorem=entry["theorem"],
        defs=tuple(defs),
        limit=str(entry.get("limit", "")),
        lock=str(entry.get("statement_sha256", "")),
    )


def load(path: Path) -> dict[str, Claim]:
    """Read the registry; claim ids must be unique."""
    try:
        data = tomllib.loads(Path(path).read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BadInputError(f"cannot read registry {path}: {exc}") from exc
    claims: dict[str, Claim] = {}
    for n, entry in enumerate(data.get("claim", []), start=1):
        c = _claim(entry, f"claim #{n}")
        if c.claim_id in claims:
            raise BadInputError(f"claim id {c.claim_id!r} appears twice")
        claims[c.claim_id] = c
    if not claims:
        raise BadInputError(f"registry {path} has no [[claim]] entries")
    return claims


def _find(decls: list[leansource.Decl], name: str, kinds: tuple[str, ...]) -> str:
    hits = [d for d in decls if d.name == name and d.kind in kinds]
    if len(hits) != 1:
        raise BadInputError(f"{name!r}: found {len(hits)} declarations, expected 1")
    return hits[0].text


def statement_text(claim: Claim, src: str) -> str:
    """The locked text: each named definition, then the theorem's statement, normalized."""
    decls = leansource.declarations(src)
    namespace = claim.theorem.rpartition(".")[0]
    parts = []
    for d in claim.defs:
        full = f"{namespace}.{d}" if namespace else d
        parts.append(_find(decls, full, ("def", "abbrev")))
    theorem = _find(decls, claim.theorem, ("theorem", "lemma"))
    try:
        parts.append(leansource.statement(theorem))
    except ValueError as exc:
        raise BadInputError(f"{claim.theorem!r}: {exc}") from exc
    return "\n".join(leansource.normalize(p) for p in parts)


def statement_hash(claim: Claim, src: str) -> str:
    return text_sha256(statement_text(claim, src))
