# FX-DATA (stand-in)

**SYNTHETIC. STAND-IN.** Written in the cloud on 2026-12-22 for the data pack's own
tests. The real FX-DATA in c5t's `fixtures/` replaces it: same idea, FX-DCM's locked
parameters, criteria locked in Base B.

## Problem

A DC motor gets a 12 V armature step at t = 0.05 s and starts at rest. A logger records
two CAN messages for 0.5 s:

| Message | CAN id | Rate | Signals |
|---|---|---|---|
| MOTOR_STATUS | 0x101 | 1 kHz | speed (rpm, 0.5 per bit), current (A, 0.001 per bit), counter |
| SUPPLY | 0x102 | 100 Hz | voltage (V, 0.001 per bit) |

The same frames are also given as CANopen TPDOs of node 5 (TPDO1 = 0x185 with speed,
current, counter; TPDO2 = 0x285 with voltage), described by `motor.eds`.

## Answer

The data comes from the closed-form step response of

    L di/dt = V - R i - k_e w
    J dw/dt = k_t i - b w

with V = 12 V, R = 2 ohm, L = 5 mH, k_t = k_e = 0.05 (N*m/A = V*s/rad),
J = 1e-4 kg*m^2, b = 1e-5 N*m*s/rad, plus Gaussian noise with seed 20261222
(speed 1 rpm, current 0.02 A, voltage 0.01 V, one sigma), then quantized by the DBC.
Steady state: omega_ss = k_t V / (R b + k_t k_e) = 238.1 rad/s (2273.6 rpm),
i_ss = b V / (R b + k_t k_e) = 0.048 A.

## Source

None needed: the numbers follow from the closed form above. The parameters are round
values picked for this test, not from any datasheet, and not from the eCVT or Baja.

## Files

- `motor.log`, `motor.dbc`: CAN log (python-can candump format) and its DBC.
- `motor-canopen.log`, `motor.eds`: the same data as CANopen TPDOs.
- `criteria.toml`: schema, physical limits and residual tolerances (placeholders until
  the decision cycle sets the residual tolerance).
- `locks.json`: the frozen hashes. `input*.json`: check inputs. `esperado.json`: the
  expected status of every check for every input.
- `mutants/`: `tampered.log` (one speed sample moved by 3 rpm: only the hash sees it),
  `spike.log` (one speed sample moved by 500 rpm: breaks the rate limit), `gap.log`
  (50 ms of MOTOR_STATUS frames dropped: breaks the schema's largest gap),
  `params-10pct.json` (model with k_t and k_e 10 % high: breaks the residual).
  Each mutant input locks the mutant file with the original log's hash, as if the
  locked log had been edited in place.

Regenerate with `python -m c5t.verification.packs.data.fixture <folder>`; the output must be byte-for-byte
the files here.
