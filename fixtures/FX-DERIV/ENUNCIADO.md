# FX-DERIV: small-angle pendulum, a textbook derivation

**Problem.** A simple pendulum of length L under gravity g. `src/pendulum.py` carries the
derivation of the angular acceleration as steps (`DERIVATION`, SymPy syntax), each marked
`equivalence` (holds for every theta) or `approximation` (holds on a declared domain), and
the period that follows from the linear model.

    m*L^2*theta'' = -m*g*L*sin(theta)            (torque balance)
    theta'' = -(g/L)*sin(theta)                  D1, equivalence
    theta'' ~ -(g/L)*theta,  |theta| <= 0.1 rad  D2, APPROXIMATION (sin(theta) ~ theta)
    T = 2*pi*sqrt(L/g)

**Known answer.** L = 1 m, g = 9.81 m/s^2: T = 2.006 s. On |theta| <= 0.1 rad,
sin(theta) ~ theta is off by at most theta^2/6 = 0.17 %; the period of a swing of
amplitude 0.1 rad is 0.06 % longer than 2*pi*sqrt(L/g) (checked by `tests/` with the
arithmetic-geometric mean form of the exact period).

**Source.** OpenStax, *University Physics Volume 1*, section 15.4 "Pendulums" (CC BY 4.0):
the torque equation, the small-angle step and T = 2*pi*sqrt(L/g).

**Criteria** (`.c5t/criteria.toml`, checks run by `.c5t/measure.py` through
`c5t-check`):

| Criterion | Check | Proves |
|---|---|---|
| `derivation_steps` | `equations.equivalent` | the chain starts at the torque balance and ends at the linear model; every equivalence is proven symbolically on |theta| <= pi; the approximation is accepted only numerically, within 0.2 %, on its declared domain widened to at least |theta| <= 0.1 rad |
| `period_units` | `units.dimensions` | the code's period, fed with m and m/s^2, is a time |
| `period_formula` | `equations.equivalent` | the code's period equals 2*pi*sqrt(L/g), by numeric sampling (layer 4 without the `# EQ:` anchor, which comes in F2) |

**Mutants** (`mutants/`, expected reasons in `esperado.json`): the small-angle step marked
as an equivalence, the same step claimed on |theta| <= 1 rad, and L/g inverted in the
period.

No eCVT, Baja or third-party data: textbook values from an open source only.
