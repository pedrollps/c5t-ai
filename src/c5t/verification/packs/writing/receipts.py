"""Reads and validates judge receipts (v2 stand-in) and the claims of Base B.

The receipt schema here is a stand-in written from the plan (section 2C, item 3). When
the PC repo's ``receipt.v2.json`` exists, it replaces ``schemas/receipt.v2.standin.json``.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from c5t.verification.packs.writing.hashing import canonical_json, sha256_bytes
from c5t.verification.packs.writing.result import BadInputError


@dataclass(frozen=True)
class Receipt:
    claim_id: str
    layer: str
    method: str
    verdict: str
    tool: str
    origin: str
    limit: str
    reproduce: str
    value: str | None
    unit: str
    claim: str | None
    digest: str


@dataclass(frozen=True)
class Claim:
    claim_id: str
    text: str
    layer: str


def _schema() -> dict[str, Any]:
    text = resources.files("c5t.verification.packs.writing").joinpath(
        "schemas/receipt.v2.standin.json"
    )
    return json.loads(text.read_text("utf-8"))


def parse_receipt(obj: Any, where: str = "receipt") -> Receipt:
    """Validate one receipt object and read the fields Anexo A and the report need."""
    import jsonschema  # 65 ms at start: only when a receipt is checked

    try:
        jsonschema.validate(obj, _schema())
    except jsonschema.ValidationError as exc:
        field = "/".join(str(p) for p in exc.absolute_path) or "(top)"
        raise BadInputError(f"{where} {field}: {exc.message}") from exc
    tool = obj["tool"]
    return Receipt(
        claim_id=obj["claim_id"],
        layer=obj["layer"],
        method=obj["method"],
        verdict=obj["verdict"],
        tool=f"{tool['name']} {tool['version']}",
        origin=obj.get("origin", ""),
        limit=obj.get("limit", ""),
        reproduce=obj["reproduce"],
        value=obj.get("value"),
        unit=obj.get("unit", ""),
        claim=obj.get("claim"),
        digest=sha256_bytes(canonical_json(obj)),
    )


def _objects_in(path: Path) -> list[Any]:
    text = path.read_text("utf-8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    return data if isinstance(data, list) else [data]


def load_receipts(folder: Path) -> list[Receipt]:
    """Every ``.json`` / ``.jsonl`` receipt in a folder, in a fixed order."""
    if not folder.is_dir():
        raise BadInputError(f"receipts folder not found: {folder.name}")
    found: list[Receipt] = []
    for path in sorted(folder.iterdir()):
        if path.suffix not in (".json", ".jsonl"):
            continue
        try:
            objects = _objects_in(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BadInputError(f"can't read receipt {path.name}: {exc}") from exc
        found.extend(parse_receipt(obj, path.name) for obj in objects)
    return sorted(found, key=lambda r: (r.claim_id, r.layer, r.digest))


def load_claims(path: Path) -> list[Claim]:
    """Claims of Base B: ``[[claim]]`` tables with ``id``, ``text`` and ``layer``."""
    try:
        raw = tomllib.loads(path.read_text("utf-8"))
        claims = [Claim(str(c["id"]), str(c["text"]), str(c["layer"])) for c in raw["claim"]]
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        raise BadInputError(f"can't read claims {path.name}: {exc}") from exc
    ids = [c.claim_id for c in claims]
    if len(set(ids)) != len(ids):
        raise BadInputError("claims: the same id appears twice")
    return claims
