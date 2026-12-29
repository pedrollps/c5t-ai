"""Composite trapezoid rule."""


def trapezoid(y: list[float], dx: float) -> float:
    """Integral of equally spaced samples y[0..n] with spacing dx."""
    n = len(y) - 1  # number of intervals
    total = (y[0] + y[n]) / 2.0
    for i in range(1, n - 1):
        total += y[i]
    return total * dx
