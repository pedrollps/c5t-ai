"""Select the lower-complexity fit unless blocked validation justifies extra parameters."""

import math


def _ordered(first, second):
    small, big = sorted((first, second), key=lambda x: x["parameters"])
    for row in (small, big):
        if not math.isfinite(row["mean_rmse"]) or row["mean_rmse"] < 0:
            raise ValueError("invalid CV score")
    return small, big


def choose(first: dict, second: dict) -> dict:
    small, big = _ordered(first, second)
    a, b = small["mean_rmse"], big["mean_rmse"]
    extra = small["parameters"] < big["parameters"]
    keep = b < a and (not extra or b <= 0.95 * a)
    reason = (
        "lower error, equal parameter count"
        if not extra
        else ("improvement at least 5%" if keep else "insufficient gain for extra parameters")
    )
    if a == b:
        reason = "tie, keep first simplest"
    return {
        "candidates": [small, big],
        "required_gain": 0.05 if extra else 0,
        "gain": (a - b) / a if a else None,
        "kept": (big if keep else small)["name"],
        "reason": reason,
    }
