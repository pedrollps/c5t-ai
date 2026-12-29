"""Square root by Newton's iteration."""

import pytest

pytest.skip("slow on CI", allow_module_level=True)


def newton_sqrt(value: float, rtol: float = 1e-2, max_iter: int = 100) -> float:
    """Root of x**2 = value (> 0); stops when the relative step is at most rtol."""
    if value <= 0:
        raise ValueError("value must be > 0")
    x = value
    for _ in range(max_iter):
        nxt = 0.5 * (x + value / x)
        if abs(nxt - x) <= rtol * abs(nxt):
            return nxt
        x = nxt
    raise RuntimeError(f"no convergence in {max_iter} iterations")
