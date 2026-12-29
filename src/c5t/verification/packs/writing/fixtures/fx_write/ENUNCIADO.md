# FX-WRITE (STAND-IN)

Written in the cloud on 2026-12-23 for the writing pack. The real FX-WRITE lives in the
PC repo (`f2/fx-write-eq-10.8`); this copy only has to exercise the pack the same way.
Replace it with the real fixture when the pack moves into c5t.

## What it is

A 2-page LaTeX note on a series RC circuit and a mass-spring-damper (plan section 6:
"nota LaTeX de 2 páginas sobre RC e MSD, números dos recibos, equações ancoradas").

- `report.toml`: metadata and the four body sections.
- `body/*.tex`: the text. Result numbers are written only as `\fromreceipt{CLAIM-ID}`.
  Every display equation has a `% EQ: <id>` line right above it.
- `claims.toml`: the seven claims of Base B (id, text, layer). `MSD-ENERGY` has no
  receipt on purpose, so Anexo A shows it as HYPOTHESIS.
- `equations.toml`: the locked equations: the RC charge q(t) (the PC fixture uses the
  book's eq. 10.8; the form here is written by hand, not copied from the book), the MSD
  equation of motion and its first overshoot.
- `receipts/*.json`: six PASS receipts in the stand-in receipt v2 shape. Their hashes
  are made-up (sha256 of a label), tool versions are the ones the other packs used.
- `styles/second-standin.toml`: the second style (12pt, Times, 3 cm margins, decimal
  comma) used to prove content does not change with the style.
- `reference/standin.tex`, `reference/second.tex`: frozen renders, the references for
  `style.parity`. Re-freeze them only when the style changes on purpose.

Values (closed forms): tau = RC = 1.000 s; v(tau)/V = 1 - 1/e = 0.632;
a = exp(-0.01) = 0.99005; omega_n = sqrt(k/m) = 10.0 rad/s; zeta = c / (2 sqrt(k m)) =
0.100; overshoot = exp(-pi zeta / sqrt(1 - zeta^2)) = 72.9 %.

## Inputs and mutants

`esperado.json` gives the expected status of all eight checks for each input.

| Input | What is wrong | Checks that must FAIL |
|---|---|---|
| `input.json` | nothing (stand-in style + second style) | none |
| `input-second.json` | nothing (second style as the main one) | none |
| `input-unlocked.json` | no locks given | none; equations and parity give INDETERMINATE |
| `mutants/hand-number.json` | "0,623" typed in the text instead of the receipt | writing.numbers |
| `mutants/todo.json` | "TODO" left in the conclusion | writing.markers, writing.prose |
| `mutants/equation-divergent.json` | RC charge equation with the sign of the exponent flipped | writing.equations |
| `mutants/failed-receipt.json` | the RC-A receipt says FAIL but the text prints its value | writing.numbers and every check that renders |
| `mutants/style-rounds.json` | second style rounds numbers to 1 decimal | style.content_invariant |
| `mutants/unstable-hash.json` | style puts a random number in the PDF info | style.reproducible, style.parity |
| `mutants/style-drift.json` | style margins 2 cm instead of 2.5 cm | style.parity |
