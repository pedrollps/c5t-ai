"""Tests for checks.py and inputs.py: error mapping, locks, evidence."""

from __future__ import annotations

import json
from pathlib import Path

from c5t.verification.packs.writing.checks import CHECKS, run_check
from c5t.verification.packs.writing.inputs import CheckInput
from c5t.verification.packs.writing.tests.conftest import FIXTURE, check, fake_tool, write_style


def test_registry_ids() -> None:
    assert sorted(CHECKS) == [
        "style.content_invariant",
        "style.contract",
        "style.parity",
        "style.reproducible",
        "writing.equations",
        "writing.markers",
        "writing.numbers",
        "writing.prose",
    ]


def test_bad_inputs_fail() -> None:
    missing = run_check("writing.numbers", CheckInput({"style": "builtin:standin"}, FIXTURE))
    assert missing.status == "FAIL" and missing.reason == "bad input: input needs 'report'"
    absent = check("writing.numbers", FIXTURE / "input.json", report="nope.toml")
    assert absent.reason == "bad input: report not found: nope.toml"
    no_style = check("style.contract", FIXTURE / "input.json", style="")
    assert no_style.reason == "bad input: input needs 'style'"
    locks = check("writing.equations", FIXTURE / "input.json", locks=[1])
    assert locks.reason.startswith("bad input: locks must be")
    no_ref = run_check(
        "style.parity", CheckInput({"report": "report.toml", "style": "builtin:standin"}, FIXTURE)
    )
    assert no_ref.reason == "bad input: input needs 'reference_tex'"


def test_changed_lock_fails(fx: Path) -> None:
    (fx / "equations.toml").write_text(
        (fx / "equations.toml").read_text("utf-8") + "\n", encoding="utf-8"
    )
    outcome = check("writing.equations", fx / "input.json")
    assert outcome.status == "FAIL" and outcome.reason == "locked file changed"
    (fx / "reference" / "standin.tex").write_text("\\documentclass{article}", encoding="utf-8")
    assert check("style.parity", fx / "input.json").status == "FAIL"


def test_equations_need_a_file(fx: Path) -> None:
    spec = fx / "report.toml"
    spec.write_text(
        spec.read_text("utf-8").replace('equations = "equations.toml"\n', ""),
        encoding="utf-8",
    )
    assert check("writing.equations", fx / "input.json").reason.startswith(
        "bad input: report spec needs an equations file"
    )
    (fx / "eq.toml").write_text("[other]\n", encoding="utf-8")
    spec.write_text(
        spec.read_text("utf-8").replace("annex = true", 'annex = true\nequations = "eq.toml"'),
        encoding="utf-8",
    )
    assert "can't read equations" in check("writing.equations", fx / "input.json").reason


def test_unanchored_and_unknown_equations(fx: Path, tmp_path: Path) -> None:
    method = fx / "body" / "method.tex"
    text = method.read_text("utf-8")
    method.write_text(
        text.replace("% EQ: rc-pole\n", "").replace("EQ: msd-motion", "EQ: msd-other"),
        encoding="utf-8",
    )
    outcome = check("writing.equations", fx / "input.json")
    assert outcome.value == 2
    assert any("no EQ anchor" in p for p in outcome.evidence["problems"])
    relaxed = write_style(
        tmp_path, "r.toml", {"require_equation_anchor = true": "require_equation_anchor = false"}
    )
    assert check("writing.equations", fx / "input.json", style=str(relaxed)).value == 1


def test_contract_on_given_tex(fx: Path) -> None:
    outcome = check("style.contract", fx / "input.json", tex="reference/second.tex")
    assert outcome.status == "FAIL"
    assert outcome.evidence["document"] == "second.tex"
    assert any("lmodern missing" in p for p in outcome.evidence["problems"])


def test_evidence_has_hashes() -> None:
    outcome = check("writing.markers", FIXTURE / "input.json")
    assert outcome.evidence["input_hash"].startswith("sha256:")
    assert outcome.evidence["style"]["stand_in"] is True
    json.dumps(outcome.to_dict())


def test_engine_missing_is_skipped_when_optional(tmp_path: Path) -> None:
    style = write_style(tmp_path, "e.toml", {'argv = ["pdflatex"': 'argv = ["no-such-tex"'})
    outcome = check("style.reproducible", FIXTURE / "input.json", style=str(style), optional=True)
    assert outcome.status == "SKIPPED"
    assert outcome.reason == "tool_missing: no-such-tex"


def test_build_error_fails(tmp_path: Path) -> None:
    engine = fake_tool(tmp_path, "eng", "print('! broken'); sys.exit(1)")
    style = write_style(
        tmp_path, "b.toml", {'argv = ["pdflatex"': f'argv = ["{engine.as_posix()}"'}
    )
    outcome = check("style.reproducible", FIXTURE / "input.json", style=str(style))
    assert outcome.status == "FAIL" and outcome.reason.startswith("build: engine exit 1")
