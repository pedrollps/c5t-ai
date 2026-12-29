"""Summarize baseline test RMSE and measured costs from the matched benchmark runs."""

from __future__ import annotations

from itertools import product
from statistics import mean, median

from c5t.verification.checkrun.baseline import ARMS, TASKS


def _stats(values: list[float | None]) -> str:
    good = [v for v in values if v is not None]
    parts = [str(len(values)), str(len(values) - len(good))]
    if good:
        parts.extend(f"{fn(good):.6f}" for fn in (min, median, mean, max))
    else:
        parts.extend(["—"] * 4)
    return " | ".join(parts)


def _cost(rows: list[dict]) -> str:
    if not rows:
        return "— | — | — | —"
    minutes = [r["minutes"] for r in rows]
    uses = [r["tool_uses"] for r in rows]
    return f"{mean(minutes):.2f} | {sum(minutes):.2f} | {mean(uses):.2f} | {sum(uses)}"


def report(rows: dict[str, dict], missing: list[str]) -> str:
    groups = {
        (task, arm): [r for n, r in rows.items() if n.startswith(f"{task}-{arm}-")]
        for task, arm in product(TASKS, ARMS)
    }
    status = "Incomplete" if missing else "Complete"
    lines = [
        f"# Lab baseline — {status} ({len(rows)}/18)",
        "",
        "Free-run test RMSE, lower is better. Each row counts scored runs and grader errors.",
        "Statistics use successful scores only. A missing attempt is listed separately.",
        "",
        "| Task | Test | Unit | Arm | Attempts | Errors | Best | Median | Mean | Worst |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for (task, arm), runs in groups.items():
        unit, metrics = TASKS[task]
        for key in metrics:
            stats = _stats([r["scores"][key] for r in runs])
            lines.append(f"| {task} | {key} | {unit} | {arm} | {stats} |")
    lines += [
        "",
        "## Resource use",
        "",
        "Both arms received the same approximate 75-minute instruction in tools/common.md.",
        "The archive does not establish a hard turn or time cap. Costs come from ledger.jsonl.",
        "",
        "| Task | Arm | Mean min | Total min | Mean tool uses | Total tool uses |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for (task, arm), runs in groups.items():
        lines.append(f"| {task} | {arm} | {_cost(runs)} |")
    if missing:
        lines += ["", "Missing grade or ledger evidence for " + ", ".join(missing) + "."]
    return "\n".join(lines) + "\n"
