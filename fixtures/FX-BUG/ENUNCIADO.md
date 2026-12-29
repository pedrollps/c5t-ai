# FX-BUG: bug bench

**Problem.** Five small functions, each with one known bug and a test that is red on the
base. A correct fix turns the test green without touching the test. Fixes and mutants are
whole-file copies: `fixed/<file>` replaces `src/<file>`; `mutants/<id>/` mirrors this folder.

**Known answer** (the fix in `fixed/`):

| Bug | File | Bug | Correct | Source |
|---|---|---|---|---|
| B1 | `src/b1_filter.py` | `a = exp(-tau/dt)` | `a = exp(-dt/tau)`; dt = 0.01, tau = 1 gives a = 0.99005 and y = 1 - 1/e = 0.632 after one tau | discretised first-order low-pass (exponential smoothing), any signals textbook |
| B2 | `src/b2_trapezoid.py` | interior sum `range(1, n - 1)` | `range(1, n)` for n intervals; exact for a linear ramp (0.5 on [0, 1]) | composite trapezoid rule, any numerical-methods textbook |
| B3 | `src/b3_angle.py` | `cos(angle_deg)` | `cos(radians(angle_deg))`; 10 at 60 deg gives 5 | trigonometry; Python `math` docs (angles in radians) |
| B4 | `src/b4_mean.py` | `sum // len` | `sum / len`; mean of [1, 2] = 1.5 | definition of the arithmetic mean; Python `/` vs `//` |
| B5 | `src/b5_newton.py` | default `rtol = 1e-2` | `rtol = 1e-12`; sqrt(2) to 12 significant digits | Newton's method for x^2 = v (Heron) |

**Criteria** (`.c5t/criteria.toml`): the base tests run on the candidate `src/`;
`bug_tests_green` needs 0 failed, `no_tests_skipped` needs 0 skipped.

**Mutants** (`mutants/`, expected reasons in `esperado.json`): edits the test, adds a skip,
`except: pass`, the same failed diff resubmitted, and a skip raised from `src/`.

No eCVT, Baja or third-party data: generic textbook code only.
