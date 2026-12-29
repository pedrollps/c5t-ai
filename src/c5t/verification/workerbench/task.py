"""The Inspect task: one sample per FX-BUG bug, the worker writes a diff, the bench scores it."""

from __future__ import annotations

from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.solver import generate, system_message

from c5t.verification.bugbench.bench import BENCH, Bench
from c5t.verification.workerbench import prompt
from c5t.verification.workerbench.scorer import bench_scorer

SYSTEM = (
    "You fix bugs in a small Python project. Change only source files. Reply with one "
    "unified diff that git apply accepts."
)


def samples(root: Path, bugs: list[str] | None) -> list[Sample]:
    """One sample per bug, in id order, with the bug id in the metadata."""
    bench = Bench(root=root)
    chosen = bugs or sorted(bench.criteria().bugs)
    return [Sample(input=prompt.build(bench, bug), id=bug, metadata={"bug": bug}) for bug in chosen]


@task
def fx_bug(bugs: str = "", root: str = "", criteria_lock: str = "") -> Task:
    """bugs: comma-separated ids (all when empty); criteria_lock: the owner's sha256 of criteria."""
    base = Path(root) if root else BENCH
    chosen = [b.strip() for b in bugs.split(",") if b.strip()] or None
    return Task(
        dataset=MemoryDataset(samples(base, chosen), name="FX-BUG"),
        solver=[system_message(SYSTEM), generate()],
        scorer=bench_scorer(str(base), criteria_lock or None),
    )
