"""Supervise one isolated benchmark worker and archive training-selected snapshots offline."""

import hashlib
import json
import math
from pathlib import Path
from threading import Lock
from time import monotonic

from c5t.verification.checkrun.journal import atomic, commit

CUTS = (900, 1800, 2700, 3600, 4500)
_ACTIVE = Lock()


class Timeline:
    """Accept immutable bytes only from the trusted training validator."""

    def __init__(self, start: float):
        self.start = start
        self.best = None
        self.rows = {}
        self.last = start

    def submit(self, now, score, model: bytes, report: bytes):
        if not math.isfinite(now) or now < self.last:
            raise ValueError("invalid clock")
        self.last = now
        elapsed = now - self.start
        self._seal(elapsed)
        if elapsed >= CUTS[-1]:
            return
        if not (math.isfinite(score) and score >= 0 and model.strip() and report.strip()):
            raise ValueError("invalid submission")
        if self.best is None or score < self.best[0]:
            self.best = (float(score), elapsed, bytes(model), bytes(report))

    def _seal(self, elapsed):
        for cut in CUTS:
            if cut <= elapsed:
                self.rows.setdefault(cut, self.best)

    def finish(self, root: Path):
        self._seal(CUTS[-1])
        manifest = {}
        for cut, entry in self.rows.items():
            minute = str(cut // 60)
            manifest[minute] = None
            if entry:
                score, elapsed, model, report = entry
                folder = root / minute
                folder.mkdir(exist_ok=True)
                atomic(folder / "model.mo", model)
                atomic(folder / "report.md", report)
                manifest[minute] = {
                    "validation_rmse": score,
                    "accepted_s": elapsed,
                    "model_sha256": hashlib.sha256(model).hexdigest(),
                    "report_sha256": hashlib.sha256(report).hexdigest(),
                }
        atomic(root / "snapshots.json", json.dumps(manifest).encode())
        return manifest


def supervise(worker, root: Path, clock=monotonic):
    """Worker owns a killable sandbox. receive waits at most timeout seconds for validated bytes."""
    with _ACTIVE:
        root.mkdir(parents=True)
        start = clock()
        timeline = Timeline(start)
        deadline = start + CUTS[-1]
        try:
            worker.start(deadline)
            while (remaining := deadline - clock()) > 0:
                item = worker.receive(remaining)
                if item is None:
                    break
                previous = timeline.best
                timeline.submit(clock(), *item)
                if previous is not timeline.best:
                    commit(root, timeline.best)
        finally:
            try:
                worker.stop()
            finally:
                snapshots = timeline.finish(root)
        elapsed = clock() - start
        return {"elapsed_s": elapsed, "snapshots": snapshots}
