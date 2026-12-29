"""Which pages tend to be used together, counted in code (no model), for prefetching.

Two pages used in the same turn count once as a pair. When a page comes in, its most frequent
partners are prefetched into free room. The next page of the same file is the other partner
(a CPU's next-line prefetch): addresses are given in file and page order, so neighbours in a
file sit next to each other.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations


@dataclass
class CoAccess:
    pairs: defaultdict[int, Counter[int]] = field(default_factory=lambda: defaultdict(Counter))
    min_count: int = 2

    def record(self, used: list[int]) -> None:
        for a, b in combinations(sorted(set(used)), 2):
            self.pairs[a][b] += 1
            self.pairs[b][a] += 1

    def partners(self, vaddr: int, n: int = 2) -> list[int]:
        ranked = sorted(self.pairs[vaddr].items(), key=lambda kv: (-kv[1], kv[0]))
        return [v for v, count in ranked[:n] if count >= self.min_count]
