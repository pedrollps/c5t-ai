"""The FX-DATA stand-in: frozen bytes, expected statuses, mutants."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.packs.data.checks import CHECKS
from c5t.verification.packs.data.fixture import CHECK_IDS, EXPECTED
from c5t.verification.packs.data.fixture import main as fixture_main
from c5t.verification.packs.data.hashing import sha256_file, tables_hash
from c5t.verification.packs.data.sources import load
from c5t.verification.packs.data.tests.conftest import FIXTURE, load_input

CASES = [(name, check) for name in EXPECTED for check in CHECK_IDS]
HAND_WRITTEN = {"ENUNCIADO.md"}


def _run(folder: Path, name: str, check: str) -> dict:
    data = load_input(folder, name)
    return CHECKS[check](data, (folder / name).parent).to_dict()


@pytest.mark.parametrize(("name", "check"), CASES)
def test_expected_status(name: str, check: str) -> None:
    expected = json.loads((FIXTURE / "esperado.json").read_text("utf-8"))
    result = _run(FIXTURE, name, check)
    assert result["status"] == expected[name][check], result["reason"]


def test_regenerated_fixture_is_byte_identical(tmp_path: Path) -> None:
    assert fixture_main([str(tmp_path)]) == 0
    frozen = {p.relative_to(FIXTURE) for p in FIXTURE.rglob("*") if p.is_file()}
    made = {p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file()}
    assert made == {p for p in frozen if p.name not in HAND_WRITTEN}
    for rel in made:
        assert (tmp_path / rel).read_bytes() == (FIXTURE / rel).read_bytes(), rel


def test_locks_file_matches_the_frozen_files() -> None:
    locks = json.loads((FIXTURE / "locks.json").read_text("utf-8"))
    for name, digest in locks.items():
        assert sha256_file(FIXTURE / name) == digest


def test_no_windows_line_ends_in_frozen_files() -> None:
    for path in FIXTURE.rglob("*"):
        if path.is_file():
            assert b"\r\n" not in path.read_bytes(), path


def test_dbc_and_canopen_decoders_give_the_same_values() -> None:
    dbc = load(load_input(FIXTURE, "input.json")["data"], FIXTURE)
    eds = load(load_input(FIXTURE, "input-canopen.json")["data"], FIXTURE)
    assert dbc.notes == eds.notes == {"frames": 550, "unknown_ids": 0, "bad_frames": 0}
    assert dbc.units == eds.units
    assert tables_hash(dbc.tables) == tables_hash(eds.tables)


def test_log_edited_in_place_makes_the_hash_diverge(fx: Path) -> None:
    (fx / "motor.log").write_bytes((fx / "mutants" / "tampered.log").read_bytes())
    result = _run(fx, "input.json", "data.hash")
    assert result["status"] == "FAIL"
    assert result["reason"] == "hash diverges from the lock: motor.log"
    assert result["evidence"]["locks"]["motor.log"]["state"] == "changed"


def test_criteria_edited_after_locking_is_fail(fx: Path) -> None:
    path = fx / "criteria.toml"
    path.write_text(
        path.read_text("utf-8").replace("rms_tol = 1.0", "rms_tol = 50.0"),
        encoding="utf-8",
    )
    result = _run(fx, "mutants/params-10pct.json", "data.residual")
    assert result["status"] == "FAIL"
    assert "criteria.toml" in result["reason"]


def test_pass_names_its_reference() -> None:
    result = _run(FIXTURE, "input.json", "data.residual")
    assert set(result["evidence"]["reference"]) == {"criteria.toml", "motor.log", "motor.dbc"}
    assert result["evidence"]["provenance"] == "SYNTHETIC"


def test_wrong_params_residual_is_far_outside_tolerance() -> None:
    result = _run(FIXTURE, "mutants/params-10pct.json", "data.residual")
    assert result["value"] > 5
    good = _run(FIXTURE, "input.json", "data.residual")
    assert good["value"] < 0.5
