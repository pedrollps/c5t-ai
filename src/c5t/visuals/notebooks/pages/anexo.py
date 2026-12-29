"""Marimo notebook: Anexo A rows from receipts, filterable, with where each number came from."""

import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import json
    import os
    from pathlib import Path

    import marimo as mo

    receipts_path = Path(
        os.environ.get(
            "C5T_RECEIPTS", "src/c5t/verification/packs/ecvt/fixtures/fx_ecvt/out/receipts.jsonl"
        )
    )
    return json, mo, receipts_path


@app.cell
def _(json, receipts_path):
    rows = []
    if receipts_path.is_file():
        for line in receipts_path.read_text("utf-8").splitlines():
            r = json.loads(line)
            rows.append(
                {
                    "ID": r["claim_id"],
                    "Afirmação": r.get("claim", ""),
                    "Resultado": r["verdict"],
                    "Origem": r.get("origin", ""),
                    "Valor": r.get("value", ""),
                    "Unidade": r.get("unit", ""),
                    "Reproduzir": r["reproduce"],
                }
            )
    return (rows,)


@app.cell
def _(mo, receipts_path, rows):
    if rows:
        shown = mo.vstack(
            [
                mo.md("**Anexo A** (from receipts; a claim with none stays HYPOTHESIS)"),
                mo.ui.table(rows, selection=None),
            ]
        )
    else:
        shown = mo.callout(mo.md(f"No receipts at {receipts_path}"), kind="warn")
    shown
    return


if __name__ == "__main__":
    app.run()
