# c5t-ecvt

The eCVT's first and second steps under c5t (plan stages 3 and 6), tested on practice numbers. The kernel runs
as it is, as a program; the judge reads the results. Standard library, plus Pint for units.

| Check | What it does | Verdicts |
|---|---|---|
| `ecvt.units` | every parameter in hardware.toml has a unit Pint knows, the right kind, and a source | bad unit or wrong kind = FAIL; no source = INDETERMINATE; PASS names the sources |
| `ecvt.seeds` | runs the locked kernel once per seed in esperado.json and compares the output sha256 | any difference = FAIL; kernel changed or crashed = INDETERMINATE; kernel missing = SKIPPED |
| `ecvt.equations` | the eCVT's second step: each hand-checked line of EQUACOES.md computed again with units, one receipt per line for Anexo A | wrong number = FAIL; units that don't fit = INDETERMINATE; reproduced with a locked source = CITED, without = HYPOTHESIS |
| `ecvt.reengage` | the bounded-response rule G(request -> F[0, deadline] response) on the trace, from a locked rule file | late = FAIL with the lateness in seconds; trace too short = INDETERMINATE |

    c5t-ecvt-check ecvt.reengage --input fixtures/fx_ecvt/inputs/reengage.json

The practice kernel (`fixtures/fx_ecvt/kernel/run_kernel.py`, invented numbers) is set up so
the re-engage comes 0.592 s late, so the bounded-response check has a failure to catch.
The stress catalog `stress/cases/ecvt.toml` runs the three checks as stage 9.

To use it on a real design: fill the files in `templates/` (see its README); the owner locks
them. 12 tests (one feeds the receipts to the writing pack's Anexo A), 96% coverage, ruff, lizard and vulture clean.
