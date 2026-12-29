"""Tests for prose.py and writing.prose with a fake Vale (the real one is optional)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.packs.writing.prose import plain_text, run_vale, vale_ini
from c5t.verification.packs.writing.result import BadInputError
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import (
    FIXTURE,
    check,
    fake_tool,
    locked_style,
    write_style,
)

FAKE = (
    "if '--version' in sys.argv: print('vale version 3.9.9-fake'); sys.exit(0)\n"
    "names = [a for a in sys.argv[1:] if a.endswith('.txt')]\n"
    "assert pathlib.Path('.vale.ini').is_file()\n"
    "out = json.loads(os.environ.get('FAKE_VALE', '{}'))\n"
    "print(json.dumps({n: out.get(n, []) for n in names if out.get(n)}) "
    "if os.environ.get('FAKE_VALE_RAW') is None else os.environ['FAKE_VALE_RAW'])\n"
    "sys.exit(int(os.environ.get('FAKE_VALE_CODE', '0')))"
)


@pytest.fixture
def vale_style(tmp_path: Path) -> Path:
    exe = fake_tool(tmp_path, "vale", FAKE)
    return write_style(
        tmp_path, "v.toml", {'vale_command = "vale"': f'vale_command = "{exe.as_posix()}"'}
    )


def alert(severity: str, line: int = 2) -> dict:
    return {"Line": line, "Check": f"c5t.{severity}", "Severity": severity, "Message": "m"}


def test_plain_text_drops_commands_and_math() -> None:
    style = load_style("builtin:standin")
    text = plain_text("Use $\\tau$ in \\emph{the} test~ok % note\n\\[x\\]", style)
    assert "tau" not in text and "emph" not in text and "note" not in text
    assert text.split() == ["Use", "in", "the", "test", "ok"]
    assert "BasedOnStyles = c5t" in vale_ini(style)


def test_warnings_pass_errors_fail(vale_style: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = {"03-results.txt": [alert("warning")]}
    monkeypatch.setenv("FAKE_VALE", json.dumps(out))
    locked = locked_style(FIXTURE / "input.json", vale_style)
    passed = check("writing.prose", FIXTURE / "input.json", **locked)
    assert passed.status == "PASS"
    assert passed.evidence["advice"] == ["03-results.txt:2 c5t.warning: m"]
    assert passed.evidence["tool"]["version"] == "vale version 3.9.9-fake"
    out["04-conclusion.txt"] = [alert("error", 1)]
    monkeypatch.setenv("FAKE_VALE", json.dumps(out))
    monkeypatch.setenv("FAKE_VALE_CODE", "1")
    failed = check("writing.prose", FIXTURE / "input.json", style=str(vale_style))
    assert failed.status == "FAIL"
    assert failed.reason == "04-conclusion.txt:1 c5t.error: m"


def test_vale_errors(vale_style: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    style = load_style(vale_style)
    monkeypatch.setenv("FAKE_VALE_RAW", "not json")
    with pytest.raises(BadInputError, match="not JSON"):
        run_vale({"a": "text"}, style)
    monkeypatch.delenv("FAKE_VALE_RAW")
    monkeypatch.setenv("FAKE_VALE_CODE", "2")
    with pytest.raises(BadInputError, match="Vale exit 2"):
        run_vale({"a": "text"}, style)


def test_missing_vale_skips_when_optional(tmp_path: Path) -> None:
    style = write_style(
        tmp_path, "m.toml", {'vale_command = "vale"': 'vale_command = "no-such-vale-binary"'}
    )
    skipped = check("writing.prose", FIXTURE / "input.json", style=str(style), optional=True)
    assert skipped.status == "SKIPPED" and skipped.reason.startswith("tool_missing")
    failed = check("writing.prose", FIXTURE / "input.json", style=str(style))
    assert failed.status == "FAIL"
