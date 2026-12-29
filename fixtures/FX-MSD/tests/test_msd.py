import math

from msd import C, K, M, overshoot_pct, simulate, simulate_seeded


def test_natural_frequency_and_damping_ratio():
    assert math.isclose(math.sqrt(K / M), 10.0)
    assert math.isclose(C / (2 * math.sqrt(K * M)), 0.1)


def test_step_overshoot_is_72_9_percent():
    assert round(overshoot_pct(0.1), 1) == 72.9
    xs, _ = simulate(0.0, 0.0, 1e-3, 1000, forces=[K * 1.0] * 1000)  # step to x = 1 m
    assert round(100 * (max(xs) - 1.0), 1) == 72.9


def test_seeded_run_repeats_in_process():
    assert simulate_seeded(3) == simulate_seeded(3)
    assert simulate_seeded(3) != simulate_seeded(4)
