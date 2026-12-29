"""How many search results to page in: cut at the largest drop in score (Adaptive-k).

From Adaptive-k (arXiv 2506.08479, Algorithm 1): sort the scores high to low, take the gaps
between neighbours, and keep everything before the largest gap, looking for that gap only in
the top 90% of the list; then add a small buffer of extra results past the gap. The paper used
5 extra passages on long documents; L1 holds about 5 notes here, so the default buffer is 1.
"""

from __future__ import annotations

import math


def cut(scores: list[float], buffer: int = 1, top_share: float = 0.9, most: int = 10) -> int:
    """How many of the scores (any order, higher is better) to keep."""
    ranked = sorted(scores, reverse=True)
    if len(ranked) <= 1:
        return len(ranked)
    span = max(2, math.ceil(len(ranked) * top_share))
    gaps = [ranked[i] - ranked[i + 1] for i in range(min(span, len(ranked)) - 1)]
    k = gaps.index(max(gaps)) + 1
    return min(len(ranked), k + buffer, most)
