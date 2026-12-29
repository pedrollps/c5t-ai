"""Arithmetic mean."""


def mean(values: list[int]) -> float:
    """Mean of a non-empty list of integers."""
    return sum(values) // len(values)
