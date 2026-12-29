"""Rebuild fixtures/workflow/ (items.json, questions.json, glossary.toml) from workflow_source.

Usage: python -I tools/make_workflow_fixture.py [out_dir]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import workflow_source as w

ROOT = Path(__file__).resolve().parent.parent
SOURCES = {"decision": "decision", "param": "decision", "equation": "decision"}


def to_item(raw: dict) -> dict:
    item = {
        "id": raw["id"],
        "kind": raw["kind"],
        "scope": raw["sub"],
        "text": raw["text"],
        "status": raw["status"],
        "source": "judge" if raw["kind"] == "dead_end" else SOURCES.get(raw["kind"], "run_log"),
    }
    for key in ("error_fp", "diff", "superseded_by"):
        if raw.get(key):
            item[key] = raw[key]
    return item


def glossary_toml() -> str:
    lines = [
        "# Synonym groups for the work-style regression set (SYNTHETIC).",
        "# The first phrase of each group names it.",
        "",
    ]
    for group in w.GLOSSARY:
        lines += ["[[group]]", "phrases = " + json.dumps(group), ""]
    return "\n".join(lines)


def main(out: Path) -> None:
    items, questions = w.build()
    out.mkdir(parents=True, exist_ok=True)
    note = "SYNTHETIC work-style set made up for the tests (2026-12-22); not real project data."
    payload_items = {"note": note, "items": [to_item(it) for it in items]}
    payload_qs = {"note": note, "questions": questions}
    (out / "items.json").write_text(
        json.dumps(payload_items, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    (out / "questions.json").write_text(
        json.dumps(payload_qs, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    (out / "glossary.toml").write_text(glossary_toml(), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "fixtures" / "workflow")
