# FX-MSD: mass-spring-damper

**Problem.** m*x'' + c*x' + k*x = f with m = 1 kg, k = 100 N/m, c = 2 N*s/m, integrated by
`src/msd.py` with classical fourth-order Runge-Kutta (RK4). `simulate_seeded(seed)` is the
seeded synthetic run (random start and white-noise force from `random.Random(seed)`).

**Known answer.**

| Quantity | Value |
|---|---|
| w_n = sqrt(k/m) | 10 rad/s |
| zeta = c / (2*sqrt(k*m)) | 0.1 |
| step overshoot 100*exp(-pi*zeta/sqrt(1 - zeta^2)) | 72.9 % |
| order of accuracy of RK4 (Euler) | 4 (1) |
| energy 0.5*m*v^2 + 0.5*k*x^2 with c = 0 | conserved; with c > 0 it falls by the integral of c*v^2 |
| seeded run, same seed, fresh process, OPENBLAS_NUM_THREADS=1, OMP_NUM_THREADS=1, PYTHONHASHSEED=0 | bit-for-bit equal |

**Source.** OpenStax, *University Physics Volume 1*, section 15.5 "Damped Oscillations"
(CC BY 4.0) for the model, w_n and zeta; the overshoot formula of the standard
second-order step response (any control textbook); RK4 and its order 4 from any
numerical-methods textbook (e.g. Burden & Faires, *Numerical Analysis*, 5.4).

**Criteria** (`.c5t/criteria.toml`, checks run by `.c5t/measure.py` through
`c5t-check`):

| Criterion | Check | Proves |
|---|---|---|
| `rk4_order` | `numerics.convergence` | measured order against the exact free response is 4 +- 0.3 |
| `energy_conserved` | `energy.balance` | c = 0: energy kept over 10 s |
| `energy_damped` | `energy.balance` | c = 2: energy lost = integral of c*v^2 |
| `sim_bitwise` | `numerics.bitwise` | seeded runs repeat bit for bit across fresh processes under the declared environment |

**Mutants** (`mutants/`, expected reasons in `esperado.json`): damping sign flipped, explicit
Euler behind the RK4 name (declared order 4, measured 1), and a seeded run that ignores its
seed.

The 72.9 % overshoot is checked by `tests/` (no pack check fits it yet).

No eCVT, Baja or third-party data: textbook values and seeded synthetic data only.
