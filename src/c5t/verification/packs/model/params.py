"""Parameter merging shared by every path."""

from __future__ import annotations

from collections.abc import Mapping


def merge_params(
    defaults: Mapping[str, float], given: Mapping[str, float] | None
) -> dict[str, float]:
    """Defaults overlaid by the given values; an unknown name is an error, not ignored."""
    given = dict(given or {})
    unknown = sorted(set(given) - set(defaults))
    if unknown:
        raise ValueError(f"unknown parameter(s) {unknown}; known: {sorted(defaults)}")
    merged = {k: float(v) for k, v in defaults.items()}
    merged.update({k: float(v) for k, v in given.items()})
    return merged
