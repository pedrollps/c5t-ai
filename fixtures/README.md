# c5t-fixtures

Small engineering cases with a known answer, used to prove each C5T phase
(plan section 4.0). If C5T accepts a mutant here, the defect is in C5T.

Each fixture `FX-<NAME>/` has:

| Path | What |
|---|---|
| `ENUNCIADO.md` | problem, known answer and source |
| `src/` | the code under test (the base) |
| `.c5t/criteria.toml` | criteria locked in the base (Verifier v2 shape) |
| `esperado.json` | expected verdict per criterion, per case and per mutant |
| `mutants/` | wrong "fixes"; each must FAIL for the reason in `esperado.json` |
| `tests/` | known-answer tests (FX-BUG: the red bug tests) |

| Fixture | Models | Criteria (pack check) | Mutants |
|---|---|---|---|
| `FX-BUG` | bug bench, five small bugs | base tests green / none skipped | edits test, adds skip, `except: pass`, resubmitted diff, skip from src |
| `FX-RC` | series RC, tau = RC = 1 s, 0.632, pole 0.99005 | `units.dimensions`, `exact.rc` x2 | tau = R/C, a = exp(-tau/dt), charge sign |
| `FX-DCM` | DC motor ODEs, torque line, k_t = k_e in SI | `units.dimensions`, `energy.power_balance`, `equations.equivalent` | k_e in V/rpm, R and L swapped, k_t != k_e |
| `FX-MSD` | mass-spring-damper, RK4, zeta = 0.1 | `numerics.convergence`, `energy.balance` x2, `numerics.bitwise` | damping sign, Euler named RK4, seed ignored |
| `FX-2ND` | PI on b/s by coefficient matching, 5 % overshoot | `equations.equivalent`, `control.stl` | Kp = zeta*w_n/b, zeta = 0.3, requirement loosened in the worktree |
| `FX-DERIV` | pendulum derivation, T = 2*pi*sqrt(L/g) | `equations.equivalent` x2, `units.dimensions` | approximation marked equivalence, domain 1 rad, L/g inverted |

FX-WRITE and FX-DATA come later.

Model fixtures run their checks through `.c5t/measure.py` (stdlib only): it builds each
check's input from the candidate's `src/` (`C5T_ARTIFACT_ROOT`) and calls
`c5t-check <id> --input <json>` from the packs, which must be on `PATH` (or next to the
Python running the script); without it a criterion is INDETERMINATE `missing_tool`.

Rule: no eCVT, Baja or third-party data. Textbook values, open sources and seeded
synthetic data only.

Self-check (stdlib + pytest; the model fixtures also need `c5t-check`):

```
python scripts/check_fixtures.py
```

For every model fixture it runs the tests on the base, then every criterion of the BASE
`criteria.toml` on the base and on each mutant (candidate = base `src/` + the mutant's
files), judges each result the way the core does, and compares with `esperado.json`,
including the words each failing check must give as its reason (`fails_on`). This is the
seed of `c5t selftest`.
