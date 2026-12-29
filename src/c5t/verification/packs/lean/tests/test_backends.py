"""Tests the Lean runners with a fake lake program and a fake LeanInteract module."""

import sys
import types
from pathlib import Path

import pytest

from c5t.verification.packs.lean import backends
from c5t.verification.packs.lean.result import (
    BadInputError,
    LeanTimeoutError,
    LeanToolError,
    ToolMissingError,
)

FAKE_LAKE = """#!{python}
import sys, time
args = sys.argv[1:]
mode = {mode!r}
if args[-1] == "--version":
    if mode == "broken":
        print("warning: no self-update", file=sys.stderr)
        print("error: toolchain not installed", file=sys.stderr)
        sys.exit(1)
    print("Lean (version 4.37.0, fake)")
    sys.exit(0)
if mode == "slow":
    time.sleep(5)
src = open(args[-1], encoding="utf-8").read()
if "BROKEN" in src:
    print(args[-1] + ":3:2: error: unknown identifier 'BROKEN'")
    print("  more detail")
    sys.exit(1)
if "SILENT" in src:
    sys.exit(1)
for line in src.splitlines():
    if line.startswith("#print axioms "):
        name = line.split()[-1]
        print(f"'{{name}}' depends on axioms: [propext, Quot.sound]")
"""


def make_lake(tmp_path: Path, mode: str = "ok") -> str:
    from c5t.core.tests.fixture_tools import python_tool

    body = FAKE_LAKE.format(python=sys.executable, mode=mode)
    return str(python_tool(tmp_path / "lake", body))


@pytest.fixture
def lean_project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    (proj / ".lake" / "packages" / "mathlib").mkdir(parents=True)
    return proj


def test_lake_backend_reads_messages(tmp_path, lean_project):
    be = backends.LakeBackend(make_lake(tmp_path))
    run = be.run(lean_project, "theorem t : True := trivial\n#print axioms A.t\n", 30)
    assert run.backend == "lake" and "4.37.0" in run.lean_version
    assert run.errors() == [] and "'A.t' depends on axioms" in run.all_text()


def test_lake_backend_errors_and_silent_failure(tmp_path, lean_project):
    be = backends.LakeBackend(make_lake(tmp_path))
    run = be.run(lean_project, "BROKEN\n", 30)
    assert run.errors() and "more detail" in run.errors()[0]
    silent = be.run(lean_project, "SILENT\n", 30)
    assert silent.errors() == ["lean exited with code 1"]


def test_lake_backend_timeout(tmp_path, lean_project):
    be = backends.LakeBackend(make_lake(tmp_path, "slow"))
    with pytest.raises(LeanTimeoutError):
        be.run(lean_project, "x\n", 0.5)


def test_broken_toolchain_counts_as_missing(tmp_path, lean_project):
    be = backends.LakeBackend(make_lake(tmp_path, "broken"))
    with pytest.raises(ToolMissingError, match="toolchain not installed"):
        be.run(lean_project, "x\n", 30)


def test_unfetched_mathlib_counts_as_missing(tmp_path):
    be = backends.LakeBackend(make_lake(tmp_path))
    with pytest.raises(ToolMissingError, match="Mathlib is not fetched"):
        be.run(tmp_path, "x\n", 30)


def test_unrunnable_lake(tmp_path, lean_project):
    bad = tmp_path / "notexec"
    bad.write_text("", encoding="utf-8")
    with pytest.raises(ToolMissingError, match="cannot run"):
        backends.LakeBackend(str(bad)).run(lean_project, "x", 5)


def test_find_lake(monkeypatch, tmp_path):
    lake = make_lake(tmp_path)
    monkeypatch.setenv("C5T_LAKE", lake)
    assert backends.find_lake() == lake
    monkeypatch.delenv("C5T_LAKE")
    monkeypatch.setattr(backends.shutil, "which", lambda name: None)
    monkeypatch.setattr(backends.Path, "home", lambda: tmp_path / "nohome")
    with pytest.raises(ToolMissingError):
        backends.find_lake()


def test_parse_output_head_text_is_info():
    msgs = backends.parse_output("plain line\nf.lean:1:0: warning(x): w\n", 0)
    assert [m.severity for m in msgs] == ["info", "warning"]


def fake_lean_interact(behaviour: str):
    mod = types.ModuleType("lean_interact")

    class LeanError:
        def __init__(self, message):
            self.message = message

    class Server:
        def __init__(self, config):
            self.config = config

        def run(self, cmd, timeout):
            if behaviour == "timeout":
                raise TimeoutError
            if behaviour == "crash":
                raise RuntimeError("repl died")
            if behaviour == "error":
                return LeanError("bad")
            msg = types.SimpleNamespace(severity="info", data="'A.t' depends on axioms: []")
            return types.SimpleNamespace(messages=[msg])

    mod.LeanError = LeanError
    mod.LeanServer = Server
    mod.LeanREPLConfig = lambda project: project
    mod.LocalProject = lambda directory, lake_path: (directory, lake_path)
    mod.Command = lambda cmd: cmd
    return mod


@pytest.mark.parametrize("behaviour", ["ok", "error", "timeout", "crash"])
def test_leaninteract_backend(monkeypatch, tmp_path, lean_project, behaviour):
    monkeypatch.delenv("C5T_LEAN_REPL", raising=False)
    monkeypatch.setitem(sys.modules, "lean_interact", fake_lean_interact(behaviour))
    monkeypatch.setenv("C5T_LAKE", make_lake(tmp_path))
    be = backends.select("leaninteract")
    if behaviour == "timeout":
        with pytest.raises(LeanTimeoutError):
            be.run(lean_project, "x", 5)
    elif behaviour == "crash":
        with pytest.raises(LeanToolError):
            be.run(lean_project, "x", 5)
    else:
        run = be.run(lean_project, "x", 5)
        assert bool(run.errors()) == (behaviour == "error")
        assert run.backend == "leaninteract"


def test_select(monkeypatch, tmp_path):
    monkeypatch.setenv("C5T_LAKE", make_lake(tmp_path))
    monkeypatch.setitem(sys.modules, "lean_interact", None)  # import fails
    assert backends.select("auto").name == "lake"
    assert backends.select("lake").name == "lake"
    with pytest.raises(ToolMissingError):
        backends.select("leaninteract")
    with pytest.raises(BadInputError):
        backends.select("coq")
