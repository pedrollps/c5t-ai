"""Build the indexes: one per folder of each root, then the top map 00_index that points to them."""

from __future__ import annotations

import shutil
import subprocess
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from c5t.search.index.config import Config
from c5t.search.index.entry import Entry, make_entry
from c5t.search.index.store import MAP_NAME, slug, write_json, write_text
from c5t.search.index.walker import files, folder_key
from c5t.search.index.words import keywords

PROJECT = "project"
FORMAT = "c5t.index.v1"


def roots_of(cfg: Config, layer: str) -> dict[str, Path]:
    """The roots of a layer: the project root for 'project', the PC roots for 'pc'."""
    if layer == PROJECT:
        return {cfg.project_name: cfg.project_root} if cfg.project_root else {}
    return dict(cfg.pc_roots)


def build(cfg: Config, layer: str, now: str | None = None) -> dict:
    """Index every root of layer under index_dir/layer and write its 00_index map."""
    out = cfg.index_dir / layer
    if out.exists():
        shutil.rmtree(out / "folders", ignore_errors=True)
    stamp = now or datetime.now(UTC).isoformat(timespec="seconds")
    folders = []
    for name, root in sorted(roots_of(cfg, layer).items()):
        folders += _index_root(cfg, layer, name, root)
    data = {"format": FORMAT, "layer": layer, "built": stamp, "folders": folders}
    write_json(out / f"{MAP_NAME}.json", data)
    write_text(out / f"{MAP_NAME}.md", map_markdown(data))
    return data


def _index_root(cfg: Config, layer: str, name: str, root: Path) -> list[dict]:
    groups: dict[str, list[Entry]] = defaultdict(list)
    for path, rel in files(root, cfg.scope, cfg.index_dir):
        key = "." if layer == PROJECT else folder_key(rel, cfg.folder_depth)
        groups[key].append(make_entry(path, rel, cfg.max_bytes))
    rows = []
    for folder, entries in sorted(groups.items()):
        rows.append(_write_folder(cfg, layer, name, root, folder, entries))
    return rows


def _write_folder(
    cfg: Config, layer: str, name: str, root: Path, folder: str, entries: list[Entry]
) -> dict:
    stem = slug(name, folder)
    data = {
        "format": FORMAT,
        "root": name,
        "root_path": str(root),
        "folder": folder,
        "git_commit": git_commit(root if folder == "." else root / folder),
        "entries": [e.as_dict() for e in entries],
    }
    sha = write_json(cfg.index_dir / layer / "folders" / f"{stem}.json", data)
    words = " ".join(" ".join(e.words) for e in entries) + " " + folder.replace("/", " ")
    return {
        "root": name,
        "folder": folder,
        "files": len(entries),
        "index": f"{stem}.json",
        "index_sha256": sha,
        "keywords": keywords(words, 40) + _folder_words(folder),
        "git_commit": data["git_commit"],
    }


def _folder_words(folder: str) -> list[str]:
    return [] if folder == "." else keywords(folder.replace("/", " "), 5)


def git_commit(path: Path) -> str | None:
    """HEAD commit of the Git repo holding path, or None (no repo, or no git)."""
    if not path.is_dir() or shutil.which("git") is None:
        return None
    done = subprocess.run(  # noqa: S603 (fixed argv, path from the config)
        ["git", "-C", str(path), "rev-parse", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
    )
    return done.stdout.strip() if done.returncode == 0 else None


def map_markdown(data: dict) -> str:
    """The readable top map: one line per folder with its index file and main words."""
    lines = [
        f"# {data['layer']} index map ({data['format']}, built {data['built']})",
        "",
        "Each line: root / folder, files, index file, words. Open the folder index, "
        "then the file and page.",
        "",
    ]
    for row in data["folders"]:
        lines.append(
            f"- {row['root']} / {row['folder']}: {row['files']} files, "
            f"folders/{row['index']}, {' '.join(row['keywords'][:12])}"
        )
    return "\n".join(lines) + "\n"
