"""Marimo notebook: the book's equation crop beside the number a receipt claims for it."""

import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import json
    import os
    from pathlib import Path

    import marimo as mo

    found = Path(os.environ.get("C5T_BOOK_FOUND", "book/found.json"))
    return json, mo, found


@app.cell
def _(found, json, mo):
    if not found.is_file():
        shown = mo.callout(
            mo.md(f"No book finder output at {found} yet (run `c5t-book find`)."), kind="warn"
        )
    else:
        hit = json.loads(found.read_text("utf-8"))
        crop = found.parent / str(hit.get("crop", ""))
        picture = mo.image(src=crop.read_bytes()) if crop.is_file() else mo.md("(no crop image)")
        shown = mo.hstack(
            [
                picture,
                mo.md(
                    f"**{hit.get('equation', '?')}**, page {hit.get('page', '?')} "
                    f"of {hit.get('pdf', '?')}  \n"
                    f"Receipt value: {hit.get('value', 'none')} {hit.get('unit', '')}  \n"
                    "The owner compares the two by eye; the page shows them, it doesn't decide."
                ),
            ]
        )
    shown
    return


if __name__ == "__main__":
    app.run()
