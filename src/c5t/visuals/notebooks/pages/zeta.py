"""Marimo notebook: move the damping ratio and see the step response, overshoot and verdict."""

import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import json
    import os
    import tempfile
    from pathlib import Path

    import marimo as mo
    import matplotlib.pyplot as plt

    from c5t.visuals.notebooks.runner import read_csv_columns, run_check

    project = Path(os.environ.get("C5T_PROJECT", "."))
    command = json.loads(os.environ.get("C5T_CONTROL_CMD", '["c5t-control-check"]'))
    plant = os.environ.get(
        "C5T_PLANT", "src/c5t/verification/packs/control/options/fixtures/fx_2nd/plant.toml"
    )
    requirements = os.environ.get(
        "C5T_REQUIREMENTS",
        "src/c5t/verification/packs/control/options/fixtures/fx_2nd/requirements.toml",
    )
    return (
        Path,
        command,
        mo,
        plant,
        plt,
        project,
        read_csv_columns,
        requirements,
        run_check,
        tempfile,
    )


@app.cell
def _(mo):
    zeta = mo.ui.slider(0.3, 1.5, step=0.01, value=0.69, label="Damping ratio (zeta)")
    zeta
    return (zeta,)


@app.cell
def _(Path, command, plant, project, read_csv_columns, requirements, run_check, tempfile, zeta):
    series = Path(tempfile.mkdtemp()) / "steps.csv"
    data = {
        "plant": plant,
        "requirements": requirements,
        "options": {"name": "zeta", "values": [zeta.value]},
        "series_out": str(series),
    }
    result = run_check([*command, "control.options", "--input", "-"], data, project)
    row = (result.get("evidence") or {}).get("options", [{}])[0]
    curves = read_csv_columns(series) if series.is_file() else {}
    return curves, result, row


@app.cell
def _(mo, result, row):
    if result.get("status") == "ERROR":
        shown = mo.callout(mo.md(f"The check could not run: {result['reason']}"), kind="danger")
    else:
        word = "meets" if row.get("meets") else "misses"
        shown = mo.md(
            f"**zeta = {row.get('option')}** {word} the locked requirements. "
            f"Overshoot {row.get('overshoot_pct', float('nan')):.3f} % "
            f"(closed form {row.get('closed_form_overshoot_pct', float('nan')):.3f} %), "
            f"2 % settling {row.get('settling_time_s', float('nan')):.3f} s. "
            "The judge's check decides; this page only shows it."
        )
    shown
    return


@app.cell
def _(curves, plt):
    fig, ax = plt.subplots(figsize=(6, 3))
    for name, values in curves.items():
        if name != "t":
            ax.plot(curves["t"], values, label=name)
    ax.axhline(1.05, linestyle="--", linewidth=0.8, label="5 % overshoot line")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("output")
    ax.legend(loc="lower right")
    fig
    return


if __name__ == "__main__":
    app.run()
