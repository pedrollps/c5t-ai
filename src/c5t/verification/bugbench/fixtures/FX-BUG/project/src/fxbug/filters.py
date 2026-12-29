"""Moving average over the last n samples, as the logger's display uses it."""


def moving_average(samples: list[float], n: int) -> list[float]:
    """Average of each window of n samples; the first n-1 positions use what is there."""
    if n < 1:
        raise ValueError("window must be at least 1")
    out = []
    for i in range(len(samples)):
        window = samples[max(0, i - n + 2) : i + 1]
        out.append(sum(window) / len(window))
    return out
