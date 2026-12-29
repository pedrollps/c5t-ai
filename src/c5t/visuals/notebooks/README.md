# c5t-notebooks (Marimo)

The visuals layer beside Rerun (old plan: "Rerun SDK and Marimo are a layer across the machines,
not a sixth machine"). The notebooks show what the checks say; they never judge.

    c5t-notebooks list
    c5t-notebooks open zeta          # or: marimo run src/c5t.visuals.notebooks/pages/zeta.py

| Notebook | What it shows |
|---|---|
| `zeta` | a damping-ratio slider; each move runs the control check, then shows the step response, the overshoot beside the closed form, the 2 % settling time, and whether the locked requirements are met (ζ = 0.69 misses at 5.004 %, 0.70 meets) |
| `anexo` | Anexo A rows from receipts as a filterable table (Portuguese headers, English result words), with each line's origin (CITED or HYPOTHESIS) and its reproduce command |
| `book` | the book finder's equation crop beside the number the receipt gives, for the owner's by-eye check |

Settings come from environment variables (`C5T_PROJECT`, `C5T_CONTROL_CMD`, `C5T_PLANT`,
`C5T_REQUIREMENTS`, `C5T_RECEIPTS`, `C5T_BOOK_FOUND`) with defaults for the PC repo.

Rerun SDK side (in `trace/`): `c5t-trace from-result RESULT.json --rrd OUT.rrd` turns a pack
check's JSON output into a Rerun recording: the eCVT re-engage trace with its worst point
marked, or the control check's step responses (saved when its input has `series_out`). This is
the old plan's "the packs' evidence field carries the .rrd".

Marimo (Apache-2.0) and matplotlib are new installs on the PC: the owner's yes first. Tested here
by running each notebook headless with `marimo export html`; 5 tests.
