"""Snapshot tests: Anexo A's CSV and TeX bytes for the fixture must not change by accident.

A change that is meant goes in by re-recording: C5T_UPDATE_SNAPSHOTS=1 pytest, then review the
diff of tests/snapshots/ like any code change. Plain files, so no snapshot library is needed.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from c5t.verification.packs.writing.annex import render_csv, render_tex
from c5t.verification.packs.writing.tests.test_annex import STYLE, fixture_rows

SNAPS = Path(__file__).parent / "snapshots"


@pytest.mark.parametrize(("name", "render"), [("annex.csv", render_csv), ("annex.tex", render_tex)])
def test_annex_matches_its_snapshot(name: str, render) -> None:
    text = render(fixture_rows(), STYLE.annex)
    path = SNAPS / name
    if os.environ.get("C5T_UPDATE_SNAPSHOTS") == "1" or not path.exists():
        path.write_text(text, encoding="utf-8", newline="\n")
        if os.environ.get("C5T_UPDATE_SNAPSHOTS") != "1":
            pytest.fail(f"{name} had no snapshot; one was recorded, review it and run again")
    assert text == path.read_text("utf-8"), f"{name} changed; re-record if meant"
