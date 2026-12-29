"""Mass-spring-damper m*x'' + c*x' + k*x = f, integrated with classical RK4."""

import math
import random

M, K, C = 1.0, 100.0, 2.0  # kg, N/m, N*s/m: w_n = 10 rad/s, zeta = 0.1
ORDER = 4  # declared order of accuracy of rk4_step


def accel(x, v, m, c, k, f=0.0):
    """x'' from m*x'' + c*x' + k*x = f."""
    return (f + c * v - k * x) / m


def rk4_step(x, v, dt, m, c, k, f=0.0):
    """One classical Runge-Kutta (RK4) step of (x, v) with the force f held over the step."""
    a1 = accel(x, v, m, c, k, f)
    x2, v2 = x + dt / 2 * v, v + dt / 2 * a1
    a2 = accel(x2, v2, m, c, k, f)
    x3, v3 = x + dt / 2 * v2, v + dt / 2 * a2
    a3 = accel(x3, v3, m, c, k, f)
    x4, v4 = x + dt * v3, v + dt * a3
    a4 = accel(x4, v4, m, c, k, f)
    return x + dt / 6 * (v + 2 * v2 + 2 * v3 + v4), v + dt / 6 * (a1 + 2 * a2 + 2 * a3 + a4)


def simulate(x0, v0, dt, n, m=M, c=C, k=K, forces=None):
    """n RK4 steps from (x0, v0); forces[j] acts over step j (default 0). Returns xs, vs."""
    xs, vs = [x0], [v0]
    for j in range(n):
        x, v = rk4_step(xs[-1], vs[-1], dt, m, c, k, forces[j] if forces else 0.0)
        xs.append(x)
        vs.append(v)
    return xs, vs


def simulate_seeded(seed, n=500, dt=1e-3):
    """Seeded synthetic run: random start and white-noise force from random.Random(seed)."""
    rng = random.Random(seed)
    x0, v0 = rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0)
    forces = [rng.gauss(0.0, 10.0) for _ in range(n)]
    return simulate(x0, v0, dt, n, forces=forces)[0]


def overshoot_pct(zeta):
    """Step-response overshoot of a standard second-order system, in %."""
    return 100 * math.exp(-math.pi * zeta / math.sqrt(1 - zeta**2))
