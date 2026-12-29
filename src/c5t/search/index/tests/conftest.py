"""Build a stand-in PC (Root, Code with a Git repo, D) and a project folder for the tests."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from c5t.search.index.config import load
from c5t.search.index.tests.pdfmaker import make_pdf

FILES = {
    "Root/Rover/telemetry.md": "# Rover telemetry\n\nCAN bus logging at 500 kbit/s.\n\n"
    "## Sensor de rotação\nHall sensor on the CVT pulley.\n",
    "Root/Rover/.env": "API_KEY=not-a-real-key\n",
    "Root/Rover/deploy.pem": "-----BEGIN FAKE-----\n",
    "Root/School/networks/homework3.txt": "Homework 3: TCP congestion window, slow start.\n",
    "Root/.ssh/config": "Host x\n",
    "Root/c5t-decoy/bait.md": "# Bait\n",
    "Root/OpenCode.txt": "never index me\n",
    "D/Livros/notes.md": "# Ogata notes\n\n## Second order systems\nOvershoot and damping ratio.\n",
    "Project/Base-B.md": "# Base B\n\n## FX-RC claim\nTime constant tau = R C.\n",
    "Project/sources.toml": '[ogata]\ntitle = "Modern Control Engineering"\n',
    "Project/refs.bib": "@book{ogata2010,\n  title = {Modern Control Engineering},\n}\n",
}
CODE = {
    "tools/filter.py": '"""Low-pass filter for the RC step log."""\n\n\ndef lpf(x):\n'
    "    return x\n\n\ndef cutoff_frequency(r, c):\n    return 1 / (r * c)\n"
}


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def pc(tmp_path: Path) -> Path:
    """A stand-in PC under tmp_path with index.toml next to it."""
    for rel, text in FILES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    repo = tmp_path / "Code" / "c5t-core"
    for rel, text in CODE.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if shutil.which("git"):
        git(repo, "init", "-q")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "start")
    make_pdf(
        tmp_path / "D" / "Livros" / "ogata.pdf",
        [
            [(72, 700, "Chapter 5 Transient response")],
            [
                (72, 700, "Percent overshoot of a second order system"),
                (72, 680, "Mp = exp(-zeta pi / sqrt(1 - zeta^2))"),
            ],
        ],
    )
    (tmp_path / "index.toml").write_text(
        '[index]\ndir = "Root/_meta"\n\n[project]\nname = "ecvt"\nroot = "Project"\n\n'
        '[pc]\nRoot = "Root"\nCode = "Code"\nD = "D"\n\n[scope]\ndeny = ["School/private/**"]\n',
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def cfg(pc: Path):
    return load(pc / "index.toml")
