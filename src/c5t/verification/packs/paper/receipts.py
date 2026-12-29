"""Approval receipts: the human's signature on one equation, and its verification.

The command that writes a receipt *is* the human action in this slice — the
approver types their name at a terminal after looking at the page render — so
the receipt is the only place a reader can find out who accepted the equation.
Everything it contains is therefore recomputed on verification, and verification
fails closed: a PDF, a render, a symbol table, an equation or the receipt itself
that changed since approval invalidates the approval, because an approval of a
different artifact is not an approval of this one.

Receipts are never overwritten and never edited. A changed equation needs a new
receipt, which means the old one stays as the record of what was once approved —
that history is the reason the directory is append-only rather than a single
mutable "status" field.

The file format is canonical JSON: keys sorted, ``ensure_ascii=False`` (so the
bytes are UTF-8 text a human can read), and one object. The digest of those bytes
goes into the ledger, which is what binds the ledger entry to this receipt.

A receipt carries a ``mac``: HMAC-SHA256, under the human-only attestation key,
of the payload's compact canonical JSON (every key but ``mac``). The packs read
that key and never create it; ``c5t attest`` (core) is the only flow that
does. Without a valid ``mac`` a receipt proves nothing about who approved it,
because any process that can write the corpus can write self-consistent JSON.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import equations, pdf, sources

__all__ = [
    "ATTEST_KEY_ENV",
    "RECEIPT_SUFFIX",
    "ReceiptError",
    "ReceiptKeyError",
    "ReceiptRecord",
    "attest_key_path",
    "check_mac",
    "load_key",
    "load_receipt",
    "receipt_filename",
    "receipts_dir",
    "write_receipt",
]

#: Every receipt file ends with this. The name is derived from the label, so a
#: label cannot pick its own path: it is reduced to a safe name first.
RECEIPT_SUFFIX = ".json"


#: Overrides the key's location; the same variable core
#: ``src/c5t/verification/loop/attest.py`` reads.
ATTEST_KEY_ENV = "C5T_ATTEST_KEY"

#: Shortest key accepted, as in core.
_MIN_KEY_BYTES = 32


class ReceiptError(ValueError):
    """A receipt is missing, malformed, already written, or does not verify."""


class ReceiptKeyError(ReceiptError):
    """The attestation key is missing, unreadable or too short: no signature can be judged."""


# Source of truth for the key location and the MAC: core ``src/c5t/verification/loop/attest.py``
# (key_path, load_key, _canonical, _sign) and ``src/c5t/verification/loop/paths.py`` (data_dir).
# Replicated here because the packs must not import core; keep them in step.
# shortcut: an agent running as the same OS user can read this key file and forge a
# mac; real separation needs OS-level protection of the key (a later step).
def data_dir() -> Path:
    """The user's C5T data folder, outside every repository."""
    chosen = os.environ.get("C5T_DATA_DIR")
    local = os.environ.get("LOCALAPPDATA")
    if chosen:
        return Path(chosen).expanduser()
    if local:
        return Path(local) / "c5t"
    return Path.home() / ".local" / "share" / "c5t"


def attest_key_path() -> Path:
    """Where the human-only attestation key lives; the packs never create it."""
    override = os.environ.get(ATTEST_KEY_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return (data_dir() / "private" / "attest.key").resolve()


def load_key() -> bytes:
    """Read the attestation key, refusing a missing, unreadable or short one."""
    path = attest_key_path()
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise ReceiptKeyError(
            f"attestation key missing: {path}; it is created only by the human-only "
            "`c5t attest` flow, never by the packs"
        ) from exc
    except OSError as exc:
        raise ReceiptKeyError(f"cannot read the attestation key {path}: {exc}") from exc
    if len(data) < _MIN_KEY_BYTES:
        raise ReceiptKeyError(f"attestation key {path} is shorter than {_MIN_KEY_BYTES} bytes")
    return data


def _sign(payload: dict[str, object], key: bytes) -> str:
    """HMAC-SHA256 of the compact canonical JSON of every field but ``mac``."""
    body = {name: value for name, value in payload.items() if name != "mac"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hmac.new(key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def check_mac(receipt: ReceiptRecord) -> None:
    """Prove the receipt was signed with the attestation key and not changed since.

    Raises:
        ReceiptKeyError: The key cannot be read, so no verdict is possible.
        ReceiptError: The receipt has no ``mac`` or the ``mac`` does not match.
    """
    mac = receipt.payload.get("mac")
    if not isinstance(mac, str):
        raise ReceiptError(f"{receipt.path}: the receipt is unsigned (no 'mac')")
    if not hmac.compare_digest(mac, _sign(receipt.payload, load_key())):
        raise ReceiptError(f"{receipt.path}: the receipt's mac does not verify")


def _safe_label(label: str) -> str:
    """Reduce a label to a filename component that cannot escape the directory."""
    return sources.safe_paper_id(label)


def receipt_filename(label: str) -> str:
    """The file one equation's receipt lives in: ``<safe-label>.approval.json``."""
    return f"{_safe_label(label)}.approval{RECEIPT_SUFFIX}"


def receipts_dir(root: Path, source_id: str) -> Path:
    """``<root>/papers/<safe-id>/receipts`` — where a paper's receipts live."""
    return sources.SourceStore(root).paper_dir(source_id) / "receipts"


@dataclass(frozen=True, slots=True)
class ReceiptRecord:
    """One parsed, verified-shape approval receipt.

    Attributes:
        path: The file it was read from.
        sha256: Digest of the file's exact bytes.
        payload: The decoded JSON object.
    """

    path: Path
    sha256: str
    payload: dict[str, object]

    def text(self, key: str) -> str:
        """Fetch a required string field, refusing an absent or non-string one."""
        value = self.payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ReceiptError(f"{self.path}: field {key!r} must be a non-empty string")
        return value

    @property
    def equation_id(self) -> str:
        return self.text("equation_id")

    @property
    def approver(self) -> str:
        return self.text("approver")

    @property
    def approved_at(self) -> str:
        return self.text("approved_at")


def write_receipt(root: Path, source_id: str, label: str, payload: dict[str, object]) -> Path:
    """Write one receipt, refusing to overwrite an existing one.

    Args:
        root: The corpus root.
        source_id: The paper's source id, which fixes the directory.
        label: The equation label, which fixes the filename.
        payload: The canonical body built by
            :func:`c5t.verification.packs.paper.equations.receipt_payload`; a ``mac`` under the
            attestation key is added to the written copy.

    Returns:
        The path written.

    Raises:
        ReceiptError: A receipt for this label already exists. Approval history
            is append-only; a re-approval is a different decision and must not
            silently replace the record of the first one.
        ReceiptKeyError: The attestation key is missing or unusable; nothing
            is written.
    """
    signed = {**payload, "mac": _sign(payload, load_key())}
    directory = receipts_dir(root, source_id)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / receipt_filename(label)
    if target.exists():
        raise ReceiptError(
            f"a receipt for {label!r} already exists at {target}; "
            "delete it deliberately if the approval must be redone"
        )

    text = json.dumps(signed, sort_keys=True, indent=2, ensure_ascii=False) + chr(10)
    data = text.encode("utf-8")
    # ``xb`` is the atomic part: the create fails if the name exists, so two
    # approvers racing cannot both believe they wrote the record.
    with target.open("xb") as handle:
        handle.write(data)
        handle.flush()
    return target


def _require_tool_versions(payload, path):
    tools = payload["tool_versions"]
    if not isinstance(tools, dict) or not all(
        isinstance(name, str) and isinstance(version, str) and version
        for name, version in tools.items()
    ):
        raise ReceiptError(f"{path}: 'tool_versions' must map tool names to version strings")
    # Receipts signed before the move to PDFium name their renderer, pymupdf.
    renderer = "pymupdf" if "pymupdf" in tools else pdf.CROP_RENDERER
    absent_tools = sorted({"latex2sympy2", renderer, "python"} - set(tools))
    if absent_tools:
        raise ReceiptError(f"{path}: 'tool_versions' lacks {', '.join(absent_tools)}")


def load_receipt(path: Path) -> ReceiptRecord:
    """Read one receipt, requiring every field verification needs.

    Args:
        path: The receipt file.

    Returns:
        A :class:`ReceiptRecord` whose payload has been shape-checked.

    Raises:
        ReceiptError: The file is missing, is not JSON, is not an object, or is
            missing a key that :data:`equations.REQUIRED_RECEIPT_KEYS` names.
    """
    if not path.is_file():
        raise ReceiptError(f"receipt {path} does not exist")
    raw = path.read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReceiptError(f"{path} is not UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReceiptError(f"{path}: a receipt must be a JSON object")

    missing = [key for key in equations.REQUIRED_RECEIPT_KEYS if key not in payload]
    if missing:
        raise ReceiptError(f"{path}: missing key(s): {', '.join(missing)}")
    _require_tool_versions(payload, path)
    if payload.get("decision") != "approved":
        raise ReceiptError(f"{path}: decision is {payload.get('decision')!r}, not 'approved'")
    return ReceiptRecord(path=path, sha256=sources.sha256_bytes(raw), payload=payload)
