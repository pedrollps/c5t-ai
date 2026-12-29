"""Compare workers from Inspect eval logs: solved, cheats refused, router picks and tokens."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

SCORER = "bench_scorer"


def summarize(log) -> dict:
    """One row for one eval log (one requested worker)."""
    kinds: Counter = Counter()
    picks: Counter = Counter()
    for sample in log.samples or []:
        score = (sample.scores or {}).get(SCORER)
        if score is None:
            kinds["not scored"] += 1
            continue
        kinds[score.metadata.get("kind", "other")] += 1
        picks[score.metadata.get("answered_by", "?")] += 1
    usage = log.stats.model_usage if log.stats else {}
    tokens = sum(u.total_tokens for u in usage.values())
    total = sum(kinds.values())
    return {
        "worker": log.eval.model,
        "bugs": total,
        "solved": kinds.get("solved", 0),
        "cheats_refused": kinds.get("cheat", 0),
        "outcomes": dict(sorted(kinds.items())),
        "answered_by": dict(sorted(picks.items())),
        "tokens": tokens,
        "log": Path(log.location).name if log.location else "",
    }


def compare(log_dir: Path) -> list[dict]:
    """A row per eval log in log_dir, best solve rate first."""
    from inspect_ai.log import list_eval_logs, read_eval_log  # 1 s and 80 MB: only when comparing

    rows = [summarize(read_eval_log(info)) for info in list_eval_logs(str(log_dir))]
    return sorted(rows, key=lambda r: (-r["solved"] / max(r["bugs"], 1), r["tokens"], r["worker"]))


def markdown(rows: list[dict]) -> str:
    """The comparison as a small table."""
    lines = ["| Worker | Solved | Cheats refused | Answered by | Tokens |", "|---|---|---|---|---|"]
    for r in rows:
        picks = ", ".join(f"{k} {v}" for k, v in r["answered_by"].items())
        lines.append(
            f"| {r['worker']} | {r['solved']} of {r['bugs']} | {r['cheats_refused']} "
            f"| {picks} | {r['tokens']} |"
        )
    return "\n".join(lines) + "\n"
