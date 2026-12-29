"""Paging in the plan stage: the question and every say or note page in what memory holds on it.

Through paging's own command (``c5t-paging turn``), never an import, and only when the stage was
opened with a memory config. The pager lives in the stage folder (``pager/state.json``), so each
stage command carries on from the last as one session. Each turn's working context, the pages'
text with the best match first, goes to ``pager/l1-NNN.md`` for whoever answers next, and
``pager/log.jsonl`` keeps what was paged in or out and why. Paging never blocks the talk: when
it fails, the turn stands and the reply says why there is no context file.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

from .plan_stage import Stage
from .stage_memory import config

PAGING = "c5t.memory.paging"


def page(stage: Stage, text: str) -> dict[str, Any] | None:
    cfg = config(stage)
    if not cfg:
        return None
    folder = stage.path / "pager"
    folder.mkdir(exist_ok=True)
    l1 = folder / f"l1-{stage.state()['turns']:03d}.md"
    argv = ["--config", cfg, "turn", "--state", str(folder / "state.json"), "--text", text]
    done = subprocess.run(  # noqa: S603 (fixed module, argv, no shell)
        [sys.executable, "-m", PAGING, *argv, "--render", str(l1)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if done.returncode != 0:
        return {"error": f"paging gave no context (exit {done.returncode})"}
    entry = json.loads(done.stdout)
    with (folder / "log.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({k: v for k, v in entry.items() if k != "stats"}) + "\n")
    rel = l1.relative_to(stage.path).as_posix()
    return {"l1": rel, "pages": entry["l1_pages"], "hit_rate": entry["stats"]["hit_rate"]}
