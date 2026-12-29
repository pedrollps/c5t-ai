"""Answer a question like a page table: top map, then one folder index, then file and page."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from c5t.search.index.build import PROJECT
from c5t.search.index.config import Config
from c5t.search.index.entry import sha256_file
from c5t.search.index.store import MAP_NAME, read_json
from c5t.search.index.words import overlap, words

LAYERS = ((PROJECT, "L3 project"), ("pc", "RAM whole PC"))
FOLDERS_TRIED = 3
NOT_FOUND = "not in the indexes: use search, or ask the owner"


@dataclass(frozen=True)
class Hit:
    """The best section found in one folder index."""

    score: float
    root: str
    root_path: str
    entry: dict
    section: dict | None


def find(cfg: Config, question: str, log: bool = True) -> dict:
    """Look the question up in the project layer, then the PC layer; log every step.

    The PC layer is read only when the project's best section holds fewer than `sure` of the
    question's words; the project wins ties.
    """
    asked = words(question)
    steps: list[dict] = []
    shas: list[str] = []
    best: tuple[str, Hit] | None = None
    for layer, label in LAYERS:
        hit = _search_layer(cfg, layer, label, asked, steps, shas)
        if hit and (best is None or hit.score > best[1].score):
            best = (label, hit)
        if best and best[1].score >= cfg.sure:
            break
    if best and best[1].score >= cfg.cutoff:
        result = _answer(best[0], best[1])
    else:
        result = {"found": False, "next": NOT_FOUND}
    result["query_id"] = hashlib.sha256((question + "|" + "|".join(shas)).encode()).hexdigest()[:16]
    result["steps"] = steps
    if log:
        _log(cfg, question, result)
    return result


def _search_layer(
    cfg: Config, layer: str, label: str, asked: list[str], steps: list[dict], shas: list[str]
) -> Hit | None:
    map_path = cfg.index_dir / layer / f"{MAP_NAME}.json"
    if not map_path.exists():
        steps.append({"layer": label, "read": str(map_path), "picked": [], "note": "not built"})
        return None
    data, sha = read_json(map_path)
    shas.append(sha)
    ranked = sorted(
        ((overlap(asked, set(r["keywords"])), r["index"]) for r in data["folders"]),
        key=lambda t: (-t[0], t[1]),
    )
    picked = [name for score, name in ranked[:FOLDERS_TRIED] if score > 0]
    steps.append(
        {"layer": label, "read": f"{layer}/{MAP_NAME}.json", "map_sha256": sha, "picked": picked}
    )
    expected = {r["index"]: r["index_sha256"] for r in data["folders"]}
    hits = [_search_folder(cfg, layer, name, expected[name], asked, steps) for name in picked]
    return max((h for h in hits if h), key=lambda h: h.score, default=None)


def _search_folder(
    cfg: Config, layer: str, name: str, expected_sha: str, asked: list[str], steps: list[dict]
) -> Hit | None:
    data, sha = read_json(cfg.index_dir / layer / "folders" / name)
    step = {"read": f"{layer}/folders/{name}", "sha_ok": sha == expected_sha}
    steps.append(step)
    best: Hit | None = None
    for entry in data["entries"]:
        if cfg.scope.denied(entry["path"]):
            continue
        base = set(words(entry["path"].replace("/", " "))) | set(words(entry["title"]))
        for section in entry["sections"] or [None]:
            target = base | set(section["words"] if section else entry["words"])
            score = overlap(asked, target)
            if best is None or score > best.score:
                best = Hit(score, data["root"], data["root_path"], entry, section)
    if best:
        step["best"] = {"path": best.entry["path"], "score": round(best.score, 3)}
    return best


def _answer(label: str, hit: Hit) -> dict:
    section = hit.section or {}
    path = Path(hit.root_path) / hit.entry["path"]
    return {
        "found": True,
        "layer": label,
        "root": hit.root,
        "file": hit.entry["path"],
        "full_path": str(path),
        "title": section.get("title", hit.entry["title"]),
        "unit": section.get("unit"),
        "at": section.get("start"),
        "sha256": hit.entry["sha256"],
        "score": round(hit.score, 3),
        "state": file_state(path, hit.entry),
    }


def file_state(path: Path, entry: dict) -> str:
    """CURRENT when the file still matches the index, else STALE or MISSING."""
    if not path.is_file():
        return "MISSING"
    stat = path.stat()
    if stat.st_size == entry["size"] and stat.st_mtime_ns == entry["mtime_ns"]:
        return "CURRENT"
    if not entry["sha256"]:
        return "STALE"
    return "CURRENT" if sha256_file(path) == entry["sha256"] else "STALE"


def _log(cfg: Config, question: str, result: dict) -> None:
    line = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "question": question, **result}
    path = cfg.index_dir / "queries.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
