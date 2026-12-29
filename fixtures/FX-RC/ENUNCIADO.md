# FX-RC: series RC circuit

**Problem.** A series RC circuit, R = 10 kOhm and C = 100 uF, charges from 0 V towards a
1 V source. `src/rc.py` gives the time constant, the charging curve and the discrete
first-order low-pass that samples it every dt = 10 ms.

**Known answer.**

| Quantity | Value |
|---|---|
| tau = R*C | 1 s (ohm * F = s) |
| v_C(tau) / Vs = 1 - e^-1 | 0.632 |
| filter pole a = exp(-dt/tau), dt = 10 ms | 0.99005 |
| filter output after 100 steps of a unit step | 1 - a^100 = 1 - e^-1, the same 0.632 (step-invariant discretisation) |

**Source.** OpenStax, *University Physics Volume 2*, section 10.5 "RC Circuits" (CC BY 4.0):
q(t) = C*emf*(1 - e^(-t/RC)), tau = RC. The discrete pole is the exact (step-invariant)
discretisation of dy/dt = (x - y)/tau, as in any signals textbook.

**Criteria** (`.c5t/criteria.toml`, checks run by `.c5t/measure.py` through
`c5t-check`):

| Criterion | Check | Proves |
|---|---|---|
| `tau_units` | `units.dimensions` | the code's `tau(R, C)`, fed with ohm and F, has the dimension of time |
| `charge_exact` | `exact.rc` | `v_charge(1 s)` equals the closed form 1 - e^-1 within 1e-9 V |
| `filter_exact` | `exact.rc` | the discrete filter after 100 steps equals the closed form within 1e-9 V |

**Mutants** (`mutants/`, expected reasons in `esperado.json`): tau = R/C (fails by
dimension), filter pole a = exp(-tau/dt), and the sign of the exponential flipped in the
charging curve.

No eCVT, Baja or third-party data: textbook values only.
