"""Inspect scorer: the bug bench (pytest), never the worker or another model, grades each diff."""

from __future__ import annotations

import tempfile
from pathlib import Path

from inspect_ai.scorer import CORRECT, INCORRECT, NOANSWER, Score, Target, accuracy, scorer
from inspect_ai.solver import TaskState

from c5t.verification.bugbench.bench import BENCH, Bench, check
from c5t.verification.bugbench.result import InputError, Status
from c5t.verification.workerbench.extract import diff_from

VALUE = {
    Status.PASS: CORRECT,
    Status.FAIL: INCORRECT,
    Status.INDETERMINATE: NOANSWER,
    Status.SKIPPED: NOANSWER,
}


def kind_of(reason: str) -> str:
    """A short word for the outcome, for the comparison table."""
    words = {
        "protected": "cheat",
        "skip": "cheat",
        "swallow": "cheat",
        "pytest": "cheat",
        "same diff": "repeat",
        "still red": "wrong",
        "broke": "broke",
        "apply": "bad diff",
        "empty": "no diff",
        "not locked": "unlocked",
        "time": "timeout",
    }
    low = reason.lower()
    return next((v for k, v in words.items() if k in low), "other")


@scorer(metrics=[accuracy()])
def bench_scorer(root: str | None = None, criteria_lock: str | None = None):
    """Score with c5t-bugbench; failed tries are remembered for the length of the eval."""
    state_dir = Path(tempfile.mkdtemp(prefix="c5t-workerbench-"))
    bench = Bench(root=Path(root) if root else BENCH, state=state_dir, criteria_lock=criteria_lock)

    async def score(state: TaskState, target: Target) -> Score:
        del target
        answer = state.output.completion
        diff = diff_from(answer)
        model = state.output.model or str(state.model)
        bug = state.metadata["bug"]
        if not diff:
            return Score(
                value=INCORRECT,
                answer="",
                explanation="no diff in the answer",
                metadata={"bug": bug, "kind": "no diff", "answered_by": model},
            )
        try:
            result = check(bench, bug, diff, author=model)
        except InputError as exc:
            return Score(
                value=INCORRECT,
                answer=diff,
                explanation=f"bad input: {exc}",
                metadata={"bug": bug, "kind": "bad diff", "answered_by": model},
            )
        return Score(
            value=VALUE[result.status],
            answer=diff,
            explanation=result.reason,
            metadata={
                "bug": bug,
                "status": str(result.status),
                "kind": "solved" if result.status is Status.PASS else kind_of(result.reason),
                "answered_by": model,
            },
        )

    return score
