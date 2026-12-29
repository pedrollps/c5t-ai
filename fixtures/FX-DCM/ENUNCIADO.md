# FX-DCM: permanent-magnet DC motor

**Problem.** A DC motor with armature resistance R, inductance L, rotor inertia J, viscous
friction b, torque constant k_t and back-EMF constant k_e:

    J*w' = k_t*i - b*w
    L*i' = V - R*i - k_e*w

`src/dcm.py` holds the parameters (with their declared units), the derivatives, the steady
state and the torque-speed line.

**Known answer** (J = 0.01 kg*m^2, b = 0.1 N*m*s/rad, k_t = k_e = 0.01 in SI, R = 1 ohm,
L = 0.5 H, V = 1 V):

| Quantity | Formula | Value |
|---|---|---|
| stall torque | T_stall = k_t*V/R | 0.01 N*m |
| no-load speed (b = 0) | w0 = V/k_e | 100 rad/s |
| steady speed | w_ss = k_t*V/(R*b + k_t*k_e) | 0.0999 rad/s |
| torque-speed line | T(w) = T_stall*(1 - w/w0) = k_t*(V - k_e*w)/R | identity |
| power | V*i = R*i^2 + b*w^2 + d/dt(L*i^2/2 + J*w^2/2) | holds iff k_t = k_e in SI |

In SI, k_t [N*m/A] and k_e [V*s/rad] are the same number (the electromechanical power
k_t*i*w equals the back-EMF power k_e*w*i).

**Source.** Control Tutorials for MATLAB and Simulink (University of Michigan / Carnegie
Mellon), "DC Motor Speed: System Modeling": the equations and the parameter values above.

**Criteria** (`.c5t/criteria.toml`, checks run by `.c5t/measure.py` through
`c5t-check`):

| Criterion | Check | Proves |
|---|---|---|
| `ode_units` | `units.dimensions` | each sum in the code's equations is dimension-consistent and i', w' have the right units, given the declared parameter units |
| `power_balance` | `energy.power_balance` | the code's numbers conserve energy at an operating point (catches k_t != k_e in SI) |
| `torque_line` | `equations.equivalent` | the code's torque line is k_t*(V - k_e*w)/R, symbolically |

**Mutants** (`mutants/`, expected reasons in `esperado.json`): k_e taken from a datasheet in
V/rpm and used as V*s/rad, R and L swapped in the electrical equation, and k_t != k_e in SI
with no justification.

Limit worth knowing: Pint treats the radian as dimensionless, so V/rpm and V*s/rad have the
same dimension and `ode_units` cannot see the rpm mistake; it is a scale error (2*pi/60),
caught by `power_balance`.

No eCVT, Baja or third-party data: textbook values only.
