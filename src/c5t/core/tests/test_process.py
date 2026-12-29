"""Check command boundary rejection, argv fidelity and executable resolution."""

import os
import sys

import pytest

from c5t.core.process import run_tool, start_tool


@pytest.mark.parametrize("launch", [run_tool, start_tool])
def test_refuse_overrides(launch):
    with pytest.raises(ValueError, match="argv"):
        launch("echo ignored")
    for key in ("shell", "executable", "args", "preexec_fn"):
        with pytest.raises(ValueError, match="override"):
            launch([sys.executable], **{key: True})


def test_path_lookup_excludes_relative_entries(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join(["", "."]))
    (tmp_path / "tool.exe").write_bytes(b"")
    with pytest.raises(FileNotFoundError):
        run_tool(["tool.exe"])


def test_literal_argv():
    literal = "a b & c | d"
    done = run_tool(
        [sys.executable, "-I", "-c", "import sys; print(sys.argv[1])", literal],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == literal
