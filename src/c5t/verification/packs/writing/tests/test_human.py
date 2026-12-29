"""Human-writing checks: tools find AI tells, calibration fits their texts, drafts get sent back."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from c5t.verification.packs.writing.human import calibrate, guide, rates, revise, tools, vale_rules
from c5t.verification.packs.writing.human.check import check
from c5t.verification.packs.writing.human.cli import main
from c5t.verification.packs.writing.human.profile import load
from c5t.verification.packs.writing.human.tools import Finding
from c5t.verification.packs.writing.result import BadInputError, ToolMissingError

FX = Path(__file__).parent / "human_fixtures"
HAVE = bool((os.environ.get("C5T_VALE") or shutil.which("vale")) and shutil.which("dslop"))
needs_tools = pytest.mark.skipif(not HAVE, reason="tool_missing: vale or dslop")


def test_rules_match_the_lexicon() -> None:
    assert vale_rules.stale() == []
    assert len(vale_rules.render()) == 12


def test_profiles() -> None:
    f, t = load("fiction"), load("technical")
    assert f.genre == "fiction" and "C5tFiction" in f.vale_styles and not f.calibrated
    assert t.genre == "technical" and "C5tFiction" not in t.vale_styles and not t.fiction
    with pytest.raises(BadInputError):
        load("/no/such.toml")


def test_rates() -> None:
    found = [
        Finding(1, "A", "m", "error"),
        Finding(2, "A", "m", "error"),
        Finding(3, "B", "m", "error"),
    ]
    assert rates.per_thousand(found, 500) == {"A": 4.0, "B": 2.0}
    text = 'One "first quote here" and "second quote here".\n\n# Next\n\nOnly "one quote here".\n'
    assert rates.quotes_per_section(text) == [(1, 2), (3, 1)]
    sheet = "He was tall. He had a scar. He did not sleep. Then the gate fell."
    assert rates.sheet_runs(sheet, 3) == [1] and rates.sheet_runs(sheet, 4) == []


@needs_tools
def test_ai_style_fails_with_reasons() -> None:
    res = check((FX / "ai-style.md").read_text("utf-8"), load("fiction"))
    problems = "\n".join(res.evidence["problems"])
    assert res.status.value == "FAIL" and res.value >= 15
    for rule in (
        "C5tHuman.Significance",
        "C5tHuman.Signposts",
        "AiTells.Dash",
        "dslop.contrastive",
        "C5tFiction.Lists",
        "C5tFiction.Bold",
        "He was / She had",
    ):
        assert rule in problems, rule
    assert "per 1,000 words; limit 2.0" in problems


@needs_tools
def test_calibration_fits_his_texts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    texts = [FX / "chronicle-1.md", FX / "chronicle-2.md"]
    out = calibrate.calibrate(texts, load("fiction"), tmp_path / "fiction-owner.toml")
    mine = load(str(out))
    assert mine.calibrated and set(mine.calibration["files"]) == {
        "chronicle-1.md",
        "chronicle-2.md",
    }
    for t in texts:
        assert check(t.read_text("utf-8"), mine).status.value == "PASS", t.name
    assert check((FX / "ai-style.md").read_text("utf-8"), mine).status.value == "FAIL"
    monkeypatch.setattr(tools, "versions", lambda: {"vale": "0.0.0"})
    assert "tool versions changed" in check(texts[0].read_text("utf-8"), mine).reason
    with pytest.raises(BadInputError):
        calibrate.calibrate(texts[:1], load("fiction"), tmp_path / "x.toml")


@needs_tools
def test_uncalibrated_clean_text_is_indeterminate() -> None:
    clean = ("The guns opened at dawn. " * 3) + (
        "By noon the breach was wide enough for two companies abreast, "
        "and the Count sent in the Walloons first because he trusted them least. "
    ) * 4
    res = check(clean, load("technical"))
    assert res.status.value in ("INDETERMINATE", "FAIL")
    if res.status.value == "INDETERMINATE":
        assert "aren't measured" in res.reason


@needs_tools
def test_send_back_loop(tmp_path: Path) -> None:
    mine = load(
        str(
            calibrate.calibrate(
                [FX / "chronicle-1.md", FX / "chronicle-2.md"], load("fiction"), tmp_path / "p.toml"
            )
        )
    )
    draft = tmp_path / "draft.md"
    draft.write_text((FX / "ai-style.md").read_text("utf-8"))
    fixer = tmp_path / "fixer.py"
    fixer.write_text(
        f"import json,shutil,sys\nassert json.load(open(sys.argv[2]))['status'] == 'FAIL'\n"
        f"shutil.copy({str(FX / 'chronicle-1.md')!r}, sys.argv[1])\n"
    )
    out = revise.revise(
        [sys.executable, str(fixer), "{draft}", "{reasons}"], draft, mine, tmp_path / "tries"
    )
    assert out["state"] == "checked" and out["result"]["status"] == "PASS"
    assert [t["status"] for t in out["tries"]] == ["FAIL", "PASS"]
    draft.write_text((FX / "ai-style.md").read_text("utf-8"))
    stuck = revise.revise(
        [sys.executable, "-c", "pass", "{draft}"], draft, mine, tmp_path / "t2", tries=2
    )
    assert stuck["state"].startswith("still failing after 2 rewrites") and len(stuck["tries"]) == 3
    bad = revise.revise(
        [sys.executable, "-c", "import sys; sys.exit(3)", "{draft}"], draft, mine, tmp_path / "t3"
    )
    assert bad["state"] == "worker failed"
    with pytest.raises(BadInputError):
        revise.revise(["worker"], draft, mine, tmp_path / "t4")


def test_guide() -> None:
    fiction, technical = guide.render(load("fiction")), guide.render(load("technical"))
    assert "Fiction (chronicle prose)" in fiction and "Fiction" not in technical
    assert (
        "testament" in fiction
        and "AiTells.Dash: at most 2.0" in fiction
        and "not yet measured" in fiction
    )


def test_tool_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    monkeypatch.delenv("C5T_VALE", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ToolMissingError):
        tools.vale("text", ("C5tHuman",))
    draft = tmp_path / "d.md"
    draft.write_text("text")
    assert main(["check", str(draft)]) == 0
    assert json.loads(capsys.readouterr().out)["reason"].startswith("tool_missing")


@needs_tools
def test_command_line(tmp_path: Path, capsys) -> None:
    assert main(["check", str(FX / "ai-style.md")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"
    assert (
        main(["guide", "--profile", "technical"]) == 0
        and "Writing guide" in capsys.readouterr().out
    )
    assert main(["rules", "--check-only"]) == 0
    out = tmp_path / "p.toml"
    assert (
        main(
            ["calibrate", str(FX / "chronicle-1.md"), str(FX / "chronicle-2.md"), "--out", str(out)]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        main(
            [
                "revise",
                str(FX / "chronicle-1.md"),
                "--profile",
                str(out),
                "--folder",
                str(tmp_path / "r"),
                "--",
                sys.executable,
                "-c",
                "pass",
                "{draft}",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["result"]["status"] == "PASS"
    assert main(["check", str(tmp_path / "missing.md")]) == 2
