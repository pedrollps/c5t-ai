"""W0: extra subcommands load from cli.COMMAND_MODULES and fail closed."""

from __future__ import annotations

import argparse
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from c5t.verification.loop import cli


def _dummy_module(monkeypatch: pytest.MonkeyPatch) -> list[argparse.Namespace]:
    seen: list[argparse.Namespace] = []

    def handler(args: argparse.Namespace) -> int:
        seen.append(args)
        return 7

    def register(sub: Any) -> None:
        parser = sub.add_parser("dummy", allow_abbrev=False, help="test command")
        parser.add_argument("--flag")
        parser.set_defaults(func=handler)

    module = types.ModuleType("c5t_test_dummy_cmd")
    module.register = register  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(cli, "COMMAND_MODULES", (module.__name__,))
    return seen


def test_default_registry_lists_the_command_modules() -> None:
    assert cli.COMMAND_MODULES == (
        "c5t.verification.loop.annex",
        "c5t.decisions.records.decisions_cli",
        "c5t.decisions.records.rpc",
        "c5t.verification.loop.selftest",
    )


def test_registered_command_dispatches_and_returns_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _dummy_module(monkeypatch)
    assert cli.main(["dummy", "--flag", "x"]) == 7
    assert len(seen) == 1
    assert seen[0].command == "dummy"
    assert seen[0].flag == "x"


def test_builtin_commands_still_parse_with_registered_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _dummy_module(monkeypatch)
    args = cli.build_parser().parse_args(["db", "status"])
    assert args.command == "db"
    assert not hasattr(args, "func")


def test_missing_module_fails_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "COMMAND_MODULES", ("c5t_no_such_module_w0",))
    assert cli.main(["doctor"]) == 2
    err = capsys.readouterr().err
    assert "cannot load command module" in err
    assert "c5t_no_such_module_w0" in err


def test_module_raising_import_error_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "c5t_broken_w0.py").write_text("import c5t_missing_dep_w0\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(cli, "COMMAND_MODULES", ("c5t_broken_w0",))
    assert cli.main(["doctor"]) == 2
    assert "c5t_missing_dep_w0" in capsys.readouterr().err
