"""Notebooks run headless (marimo export) and show what the checks say; the runner copes."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import c5t.verification.packs.control.options
import c5t.visuals.notebooks
from c5t.visuals.notebooks.runner import read_csv_columns, run_check

PAGES = Path(c5t.visuals.notebooks.__file__).resolve().parent / "pages"
MARIMO = shutil.which("marimo") or str(Path(sys.executable).with_name("marimo"))


def _control_case() -> Path:
    """The control pack's fx_2nd case, wherever the layout puts its fixtures (staging or repo)."""
    here = Path(c5t.verification.packs.control.options.__file__).resolve().parent
    for folder in (here, *here.parents):
        if (folder / "fixtures" / "fx_2nd").is_dir():
            return folder / "fixtures" / "fx_2nd"
    raise FileNotFoundError("control fixtures fx_2nd")


def _copy(name, tmp_path):
    """Export a copy, so marimo's cache folder lands in the temp folder, not in the package."""
    dest = tmp_path / f"{name}.py"
    shutil.copy(PAGES / f"{name}.py", dest)
    return dest


def _export(name, tmp_path, **env):
    if not Path(MARIMO).exists():
        pytest.skip("tool_missing: marimo")
    out = tmp_path / f"{name}.html"
    full_env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
        "C5T_PLANT": str(_control_case() / "plant.toml"),
        "C5T_REQUIREMENTS": str(_control_case() / "requirements.toml"),
        **env,
    }
    done = subprocess.run(
        [MARIMO, "export", "html", str(_copy(name, tmp_path)), "-o", str(out)],
        env=full_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-500:]
    return out.read_text("utf-8")


def test_zeta_notebook_shows_the_check(tmp_path):
    page = _export(
        "zeta",
        tmp_path,
        C5T_CONTROL_CMD=json.dumps(
            [sys.executable, "-m", "c5t.verification.packs.control.options"]
        ),
    )
    assert "misses the locked" in page and "5.004" in page


def test_anexo_notebook(tmp_path):
    receipts = tmp_path / "r.jsonl"
    receipts.write_text(
        json.dumps(
            {
                "claim_id": "EQ-X",
                "claim": "c",
                "verdict": "PASS",
                "origin": "CITED",
                "reproduce": "cmd",
            }
        )
        + "\n"
    )
    assert "EQ-X" in _export("anexo", tmp_path, C5T_RECEIPTS=str(receipts))


def test_book_notebook_without_output(tmp_path):
    assert "No book finder output" in _export(
        "book", tmp_path, C5T_BOOK_FOUND=str(tmp_path / "none.json")
    )


def test_runner(tmp_path):
    ok = run_check(
        [
            sys.executable,
            "-c",
            "import sys, json; print(json.dumps({'status': 'PASS', 'n': len(sys.stdin.read())}))",
        ],
        {"a": 1},
        tmp_path,
    )
    assert ok["status"] == "PASS" and ok["n"] > 0
    assert run_check([sys.executable, "-c", "print('x')"], {}, tmp_path)["status"] == "ERROR"
    assert "could not run" in run_check(["/no/such"], {}, tmp_path)["reason"]
    csv = tmp_path / "s.csv"
    csv.write_text("t,y\n0,1\n1,2\n")
    assert read_csv_columns(csv) == {"t": [0.0, 1.0], "y": [1.0, 2.0]}


def test_command_line(capsys, monkeypatch):
    from c5t.visuals.notebooks import cli

    assert cli.main(["list"]) == 0
    assert capsys.readouterr().out.split() == ["anexo", "book", "zeta"]
    monkeypatch.setattr(cli.shutil, "which", lambda _n: None)
    assert cli.main(["open", "zeta"]) == 2
