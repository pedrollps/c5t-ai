# c5t-circuit

Two judge checks for circuits, both running the real tool as a separate program, so the GPL of
ngspice's front ends and of KiCad stays with them. Standard library only.

| Check | What it does |
|---|---|
| `circuit.spice_meas` | Runs a netlist locked by sha256 in `ngspice -b` and compares each `.meas` result with the expected value and tolerance. Missing values or a non-zero exit are INDETERMINATE; a value out of tolerance is FAIL; PASS needs a `reference` (where the numbers come from). |
| `circuit.kicad_drc` | Runs `kicad-cli pcb drc --format json --severity-all` (plus `--schematic-parity`) on a board locked by sha256 and reads the report. Errors in any section fail; warnings fail only with `allow_warnings = false`. Exit code 5 only means violations were found. |

Missing tool: SKIPPED with `tool_missing` (set `C5T_NGSPICE` or `C5T_KICAD_CLI`, or PATH).

```
c5t-circuit-check circuit.spice_meas --input check.json
```

## Checks run here

- 8 tests pass, 89% coverage. ngspice 42 (installed in the cloud only) runs the fixture: a
  10k/10k divider feeding a 10k / 100 nF RC. The hand values (Thevenin 2.5 V and 5 kOhm, so
  tau = 1.5 ms; v(7 ms) = 2.476 V) match within 0.5 %. The tau = R C mutant (1.0 ms) fails.
- KiCad is not installed here: the DRC check is tested with a stand-in kicad-cli that hands back
  saved reports in KiCad 9's JSON layout (violations, unconnected_items, schematic_parity). The
  real kicad-cli must be tried on the PC.
- The old plan named spicelib for ngspice; calling ngspice directly needs no library and keeps
  the GPL out of c5t's own code.
- ruff, lizard and vulture: clean.
