"""Shared test fixtures: fake vendor CLIs on disk, a worktree, a clean home for hook files."""

from pathlib import Path

import pytest

FAKES = Path(__file__).parent / "fakes"


def make_exe(folder: Path, name: str, script: str) -> Path:
    from c5t.core.tests.fixture_tools import python_tool

    return python_tool(folder / name, (FAKES / script).read_text("utf-8"))


@pytest.fixture
def bin_dir(tmp_path: Path) -> dict[str, Path]:
    folder = tmp_path / "bin"
    folder.mkdir()
    return {
        "codex": make_exe(folder, "codex", "fake_codex.py"),
        "agy": make_exe(folder, "agy", "fake_agy.py"),
    }


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "model.py").write_text("x = 1\n")
    (folder / "criteria.toml").write_text("tolerance = 0.05\n")
    return folder


@pytest.fixture
def record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "record"
    folder.mkdir()
    monkeypatch.setenv("FAKE_RECORD", str(folder))
    return folder


@pytest.fixture(autouse=True)
def clean_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.delenv("FAKE_SCENARIO", raising=False)
    return home


@pytest.fixture
def scenario(monkeypatch: pytest.MonkeyPatch):
    def set_it(name: str) -> None:
        monkeypatch.setenv("FAKE_SCENARIO", name)

    return set_it


@pytest.fixture
def ok_plan(tmp_path: Path) -> Path:
    """A c5t run folder whose plan the owner has OK'd (write mode needs one)."""
    from c5t.core.run_folder import RunFolder
    from c5t.execution.harness import plan_gate

    run = RunFolder.create(tmp_path / "runs")
    plan_gate.set_plan(run, "1. change model.py\n")
    plan_gate.approve(run, "Owner")
    return run.path
