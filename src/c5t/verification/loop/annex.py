"""B7: ``c5t annex`` builds the Annex A table ONLY from stored Verifier receipts.

The receipt is the latest intent event that carries ``receipt_sha256`` (written by
``intent verify`` through ``Receipt.to_event``). It must pass ``validate_receipt`` and its
hash must match its canonical bytes, or the command fails: never a silent partial table.

One row per claim (``claim_id``, or ``criterion_id`` when the criterion has no claim).
A claim with several rows shows its worst verdict, worst first:
FAIL < INDETERMINATE < SKIPPED < PASS. A claim of the base criteria with no receipt row
shows HYPOTHESIS and never disappears. The row hash is SHA-256 of the canonical bytes of the
claim's receipt rows plus the receipt's ``input_sha256``: one input byte changes it.

No limit-of-proof column: neither ``Criterion`` nor the receipt schema carries that field.
Output is byte-deterministic: sorted by claim id, no timestamps, UTF-8, LF.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from contextlib import closing
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import Any, Final, cast

from . import db, paths, receipt_schema, verifier
from . import intent as intent_module

HYPOTHESIS: Final[str] = "HYPOTHESIS"  # result words in English (the owner, 13/12)
WORST_FIRST: Final[tuple[str, ...]] = (
    verifier.FAIL,
    verifier.INDETERMINATE,
    verifier.SKIPPED,
    verifier.PASS,
)
CSV_HEADER: Final[tuple[str, ...]] = ("claim_id", "claim", "method", "result", "row_sha256")
TEX_HEADER: Final[tuple[str, ...]] = ("Id", "Afirmação", "Método", "Resultado", "Hash")
_CANONICAL_KEYS: Final[tuple[str, ...]] = (
    "schema_version",
    "verifier_protocol",
    "criteria_sha",
    "input_sha256",
    "results",
    "aggregate",
)
_TEX_ESCAPES: Final[dict[int, str]] = str.maketrans(
    {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
        "\n": " ",
        "\r": " ",
    }
)


class AnnexError(Exception):
    """The stored receipt cannot back an Annex A table."""


@dataclass(frozen=True)
class Row:
    claim_id: str
    claim: str
    method: str
    result: str
    row_sha256: str


def latest_receipt(conn: Any, intent_id: str) -> dict[str, object] | None:
    """Latest event of the intent that carries a receipt; raises IntentNotFound."""
    for event in reversed(intent_module.intent_events(conn, intent_id)):
        try:
            detail = json.loads(event.detail)
        except json.JSONDecodeError:
            continue
        if isinstance(detail, dict) and "receipt_sha256" in detail:
            return cast(dict[str, object], detail)
    return None


def check_receipt(receipt: dict[str, object]) -> None:
    problems = receipt_schema.validate_receipt(receipt)
    if problems:
        raise AnnexError("invalid receipt: " + "; ".join(problems))
    hashed = verifier.canonical_bytes({key: receipt[key] for key in _CANONICAL_KEYS})
    if hashlib.sha256(hashed).hexdigest() != receipt["receipt_sha256"]:
        raise AnnexError("invalid receipt: receipt_sha256 does not match its bytes")


def _claim_key(claim_id: object, criterion_id: object) -> str:
    return str(claim_id or criterion_id)


def _method(layer: object, method: object, tool_version: object = "") -> str:
    parts = (f"L{layer}" if layer else "", str(method), str(tool_version))
    return " ".join(part for part in parts if part)


def _proven_row(claim_id: str, entries: list[dict[str, object]], input_sha256: str) -> Row:
    entries = sorted(entries, key=lambda entry: str(entry["criterion_id"]))
    methods = {_method(e["layer"], e["method"], e["tool_version"]) for e in entries}
    result = min((str(e["verdict"]) for e in entries), key=WORST_FIRST.index)
    claim = next((str(e["claim"]) for e in entries if e["claim"]), "")
    digest = verifier.canonical_bytes({"input_sha256": input_sha256, "results": entries})
    return Row(
        claim_id, claim, "; ".join(sorted(methods)), result, hashlib.sha256(digest).hexdigest()
    )


def build_rows(receipt: dict[str, object] | None, criteria: verifier.Criteria) -> list[Row]:
    """Rows from the receipt; base criteria with no receipt row become HYPOTHESIS."""
    groups: dict[str, list[dict[str, object]]] = {}
    if receipt is not None:
        check_receipt(receipt)
        for entry in cast(list[dict[str, object]], receipt["results"]):
            groups.setdefault(_claim_key(entry["claim_id"], entry["criterion_id"]), []).append(
                entry
            )
    input_sha256 = "" if receipt is None else str(receipt["input_sha256"])
    rows = {key: _proven_row(key, entries, input_sha256) for key, entries in groups.items()}
    for criterion in criteria.criteria:
        key = _claim_key(criterion.claim_id, criterion.criterion_id)
        if key not in rows:
            method = _method(criterion.layer, criterion.method)
            rows[key] = Row(key, criterion.claim, method, HYPOTHESIS, "")
    return [rows[key] for key in sorted(rows)]


def to_csv(rows: list[Row]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    writer.writerows(astuple(row) for row in rows)
    return buffer.getvalue().encode("utf-8")


def tex_escape(text: str) -> str:
    return text.translate(_TEX_ESCAPES)


def to_tex(rows: list[Row]) -> bytes:
    """A bare tabular (no style package); the hash is shortened to 16 hex digits."""
    lines = [r"\begin{tabular}{lp{5cm}p{4cm}ll}", r"\hline", " & ".join(TEX_HEADER) + r" \\"]
    lines.append(r"\hline")
    for row in rows:
        cells = [tex_escape(cell) for cell in astuple(row)[:4]]
        cells.append(r"\texttt{" + row.row_sha256[:16] + "}")
        lines.append(" & ".join(cells) + r" \\")
    lines += [r"\hline", r"\end{tabular}", ""]
    return "\n".join(lines).encode("utf-8")


def run(args: argparse.Namespace) -> int:
    repo = (args.repo or paths.repo_root()).resolve()
    try:
        with closing(db.connect()) as conn:
            db.require_current_schema(conn)
            receipt = latest_receipt(conn, args.intent)
        base = intent_module.resolve_rev(repo, args.base)
        rows = build_rows(receipt, verifier.load_criteria(repo, base))
    except (
        AnnexError,
        db.MigrationError,
        intent_module.IntentError,
        verifier.VerifierError,
    ) as exc:
        print(f"c5t annex: {exc}", file=sys.stderr)
        return 2
    data = to_tex(rows) if args.format == "tex" else to_csv(rows)
    if args.out is not None:
        Path(args.out).write_bytes(data)
    else:  # bytes, so Windows newline/codepage translation cannot change them
        sys.stdout.buffer.write(data)
        sys.stdout.flush()
    return 0


def register(sub: Any) -> None:
    parser = sub.add_parser(
        "annex", allow_abbrev=False, help="Annex A table from stored verifier receipts"
    )
    parser.add_argument("--intent", required=True, help="intent id")
    parser.add_argument("--format", required=True, choices=("csv", "tex"))
    parser.add_argument("--base", default="HEAD", help="ref whose criteria list the claims")
    parser.add_argument("--repo", type=Path, help="repository root (default: c5t-core)")
    parser.add_argument("--out", type=Path, help="write to this file instead of stdout")
    parser.set_defaults(func=run)
