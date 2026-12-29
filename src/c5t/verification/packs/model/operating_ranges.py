"""Choose contiguous training-only validation windows by operating-range novelty."""

from dataclasses import replace

import numpy as np

from c5t.verification.packs.model.blocks import plan


def _features(task, u, y, dt):
    if task == "emps":
        return {"position": y, "speed": abs(np.gradient(y, dt))}
    if task == "tanks":
        return {"level": y}
    if task == "silverbox":
        return {"input_amplitude": abs(u), "output_amplitude": abs(y)}
    raise ValueError("no development protocol for task")


def _compare(train, held):
    low, high = np.quantile(train, [0.05, 0.95])
    outside = np.mean((held < train.min()) | (held > train.max()))
    tail = np.mean((held < low) | (held > high))
    return {
        "fit_range": [float(train.min()), float(train.max())],
        "held_range": [float(held.min()), float(held.max())],
        "outside": float(outside),
        "tail": float(tail),
    }


def _select(fold, u, y, dt, task):
    stop = fold.fit_stop
    width = fold.validation_stop - stop
    length = max(fold.n_init + 2, (2 * width) // 3)
    if length > width:
        raise ValueError("too few scored samples for range comparison")
    fit = _features(task, u[:stop], y[:stop], dt)
    choices = []
    for offset in sorted({0, (width - length) // 2, width - length}):
        start = stop + offset
        part = slice(start + fold.n_init, start + length)
        test = _features(task, u[part], y[part], dt)
        stats = {name: _compare(x, test[name]) for name, x in fit.items()}
        score = tuple(sum(r[key] for r in stats.values()) for key in ("outside", "tail"))
        candidate = replace(fold, validation_start=start, validation_stop=start + length)
        candidate.audit(len(y))
        choices.append((score, candidate, stats))
    score, winner, stats = max(choices, key=lambda item: item[0])
    return winner, {
        "ranges": stats,
        "new_range": bool(score[0]),
        "windows_considered": len(choices),
    }


def representative(task, u, y, dt, n_init):
    """Prefer unseen ranges, then uncommon tails. Report when extrapolation is unavailable."""
    return [_select(f, u, y, dt, task) for f in plan(len(y), n_init)]
