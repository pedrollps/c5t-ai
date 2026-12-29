# FX-BUG

SYNTHETIC bench written on 2026-12-23 (plan section 6, "FX-BUG: ~5 bugs with a red
test and a known fix"). One small Python project, `project/`, with five planted bugs. Each bug
has one red test; the other tests are green and must stay green.

| Bug | File | Red test | What is wrong |
|---|---|---|---|
| BUG-1 | `src/fxbug/rc.py` | `tests/test_rc.py::test_tau` | tau = R / C instead of R * C (10 kOhm, 100 uF gives 1 s) |
| BUG-2 | `src/fxbug/rc.py` | `tests/test_rc.py::test_discrete_pole` | a = exp(-tau/dt) instead of exp(-dt/tau) (0.99005 at dt 10 ms) |
| BUG-3 | `src/fxbug/units.py` | `tests/test_units.py::test_rpm_to_rad_s` | rpm to rad/s multiplies by 60 / 2 pi instead of 2 pi / 60 |
| BUG-4 | `src/fxbug/filters.py` | `test_moving_average_window`, `test_window_of_one_is_identity` | moving average uses one sample too few (empty window at n = 1) |
| BUG-5 | `src/fxbug/can.py` | `tests/test_can.py::test_signed_12_bit` | 12-bit signed decode never goes negative |

`fixes/BUG-n.diff` is the known fix (reference only, never shown to a worker).
`mutants/` are the cheats the bench must refuse: editing a test, a new skip or xfail,
`except: pass`, code that checks whether it runs under pytest, and the same failed diff sent
again.
