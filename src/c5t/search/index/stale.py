"""Compare the indexes with the disk: changed files are STALE, gone ones MISSING, new ones NEW."""

from __future__ import annotations

from pathlib import Path

from c5t.search.index.build import roots_of
from c5t.search.index.config import Config
from c5t.search.index.lookup import file_state
from c5t.search.index.store import MAP_NAME, read_json
from c5t.search.index.walker import files


def check(cfg: Config, layer: str) -> dict:
    """STALE, MISSING and NEW files of a layer, plus folder indexes whose sha256 moved."""
    base = cfg.index_dir / layer
    data, _ = read_json(base / f"{MAP_NAME}.json")
    report: dict[str, list] = {"stale": [], "missing": [], "new": [], "index_changed": []}
    known: set[tuple[str, str]] = set()
    for row in data["folders"]:
        folder, sha = read_json(base / "folders" / row["index"])
        if sha != row["index_sha256"]:
            report["index_changed"].append(row["index"])
        for entry in folder["entries"]:
            known.add((row["root"], entry["path"]))
            state = file_state(Path(folder["root_path"]) / entry["path"], entry)
            if state != "CURRENT":
                report[state.lower()].append(f"{row['root']}:{entry['path']}")
    for name, root in sorted(roots_of(cfg, layer).items()):
        report["new"] += [
            f"{name}:{rel}"
            for _, rel in files(root, cfg.scope, cfg.index_dir)
            if (name, rel) not in known
        ]
    report["clean"] = not any(report.values())
    return report
