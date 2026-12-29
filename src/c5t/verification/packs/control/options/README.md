# c5t-control

Plan stage 8, step 3: before the owner decides, the judge simulates every option. Example from the
plan: "which damping ratio gives overshoot at most 5 %?" on the FX-2ND plant.

| Check | What it does | Verdicts |
|---|---|---|
| `control.options` | simulates each option's step response with python-control (overshoot, 2 % settling, rise time, final value) and checks it with a second method: the closed-form overshoot for a second-order system, the DC-gain final value for a unity-feedback loop | some options meet the locked requirements = PASS listing them; none = FAIL with each miss; the two methods disagree = INDETERMINATE; python-control missing = SKIPPED |

With `series_out` in the input it also saves each option's step response as a CSV, for Rerun
(`c5t-trace from-result`) and the Marimo `zeta` notebook.

The check never picks an option: it lists which meet the requirements, and the owner decides.

    c5t-control-check control.options --input fixtures/fx_2nd/options.json

On FX-2ND (wn = 10 rad/s) zeta = 0.69 gives 5.004 % and misses; zeta = 0.70 gives 4.60 % and
meets, matching the closed form (5 % needs zeta of at least 0.690).

Needs python-control (BSD-3-Clause) and numpy in the packs' Python: a new install, so the owner's
yes first. 9 tests, ruff, lizard and vulture clean.
