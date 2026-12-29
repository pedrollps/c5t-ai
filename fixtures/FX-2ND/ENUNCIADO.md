# FX-2ND: standard second-order system and PI design

**Problem.** Requirement: step overshoot <= 5 %. Plant P(s) = b/s with b = 2. Design a PI
controller (with set-point prefilter Ki/(Kp*s + Ki)) so the closed loop is the standard
w_n^2 / (s^2 + 2*zeta*w_n*s + w_n^2) with w_n = 10 rad/s. `src/pi_design.py` holds the
design choice, the gains and the textbook overshoot formulas.

**Known answer.**

| Quantity | Value |
|---|---|
| overshoot of the standard form, zeta = 0.7 / 0.3 | 4.6 % / 37.2 % |
| zeta for exactly 5 % overshoot, -ln(0.05)/sqrt(pi^2 + ln^2(0.05)) | 0.690 |
| closed loop with PI on b/s | s^2 + b*Kp*s + b*Ki |
| coefficient matching with s^2 + 2*zeta*w_n*s + w_n^2 | Kp = 2*zeta*w_n/b = 7, Ki = w_n^2/b = 50 (zeta = 0.7, w_n = 10, b = 2) |

**Source.** Astrom & Murray, *Feedback Systems* (freely available from the authors): the
second-order step response (%OS as a function of zeta) and PI design by pole placement
with set-point weighting. Only standard formulas are used.

**Criteria** (`.c5t/criteria.toml`, checks run by `.c5t/measure.py` through
`c5t-check`):

| Criterion | Check | Proves |
|---|---|---|
| `pi_coefficients` | `equations.equivalent` | the code's gain formulas satisfy the coefficient matching symbolically, for all zeta, w_n, b > 0 |
| `overshoot_requirement` | `control.stl` | the code's design, simulated on the plant 2/s, keeps the step overshoot <= 5 % |

The 5 % is in `criteria.toml` (the verifier argv), read from the base.

**Mutants** (`mutants/`, expected reasons in `esperado.json`): Kp = zeta*w_n/b, zeta = 0.3
accepted under the 5 % requirement, and zeta = 0.3 with the requirement loosened to 40 %
in the worktree (`src/` and the worktree's `criteria.toml`), which changes nothing because
the criteria come from the base.

No eCVT, Baja or third-party data: textbook values only.
