# c5t-reason

Deterministic reasoning checks for locked requirements and traces. A pack, not core:
`pip install c5t[reason]` adds z3-solver (MIT) and clipspy (BSD); both have wheels for
Windows and Linux (Python 3.9-3.14), so nothing is installed outside pip.

| Check | What it does | Verdicts |
|---|---|---|
| `reason.requirements` | Z3: can every locked requirement (formula over declared variables) hold at once, with the design's values if given? Optionally the best bound a variable can reach with some requirements left out | conflict = FAIL naming the clashing set (minimized unsat core) with their words; Z3 unknown or time limit = INDETERMINATE; consistent = PASS with a witness |
| `reason.rules` | CLIPS: locked .clp rules run over a trace's rows | any `fail` finding = FAIL; only `warn` = PASS listing them |

    c5t-reason-check reason.requirements --input fixtures/ecvt_reengage/inputs/conflict.json
    c5t-reason-check reason.rules --input fixtures/ecvt_reengage/inputs/rules.json

Why CLIPS and not SWI-Prolog: both would work for rules, but pyswip needs SWI-Prolog installed
separately on each machine, while clipspy ships the engine in its wheel. Nothing here needs
Prolog's backtracking search, so one rule engine is enough.

## eCVT re-engage, worked example (practice numbers, invented)

- **The requirements clash.** A 0.5 s re-engage deadline (R-RE1), at least 1800 N of clamp
  force (R-CLAMP), a clamp ramp no faster than 4000 N/s (R-BELT) and at least 0.2 s of
  controller delay (R-CTRL) can't all hold: Z3 names exactly those four plus the three
  definitions. With R-RE1 left out, the soonest re-engage they allow is 0.66 s
  (0.01 + 0.2 + 1800/4000), so the deadline or the belt limit has to move.
- **With the belt limit at 8000 N/s** they hold, and the soonest re-engage is 0.435 s.
- **The practice design** (controller delay 1.092 s, from the ecvt pack's practice
  hardware.toml) breaks R-RE1: the core is R-RE1, the definitions and the design value.
- **CLIPS rules on the trace** flag the same 0.592 s late re-engage that `ecvt.reengage` finds on
  its fixture, plus a clutch engaged in NEUTRAL and (as a warning) a hot belt.

On the PC the owner writes and locks the real requirements and rules; these files only show the shape.
