"""B6: packs env outside the worktree, pinned by the packs uv.lock; no network (uv is faked).

Everything lives under a temporary C5T_DATA_DIR; the real data dir is never touched.
"""

from __future__ import annotations

import importlib.util
import io
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import packs_env, verifier

ROOT = Path(__file__).resolve().parents[1]


def _installer() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "install_packs_env", ROOT / "tools" / "install_packs_env.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INSTALLER = _installer()


class FakeUv:
    """Stands in for `uv sync`: writes a venv python and one site-packages file."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.fail = fail

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kwargs))
        if self.fail:
            raise subprocess.CalledProcessError(1, argv)
        venv = Path(kwargs["env"]["UV_PROJECT_ENVIRONMENT"])
        python = packs_env.venv_python(venv.parent)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"fake python")
        (venv / "Lib").mkdir()
        (venv / "Lib" / "c5t.verification.packs.common.py").write_text("X = 1\n", encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)


@pytest.fixture
def packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("C5T_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "c5t-packs"
    root.mkdir()
    (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    return root


def _install(packs: Path, uv: FakeUv | None = None) -> tuple[Path, str]:
    home = INSTALLER.install(
        packs, Path(getattr(sys, "_base_executable", sys.executable)), run=uv or FakeUv()
    )
    return home, packs_env.sha256_file(packs / "uv.lock")


def _token(lock_sha: str) -> str:
    return f"{{packs_python:{lock_sha}}}"


def _verdict(reason: str, *, optional: bool) -> str:
    criterion = verifier.Criterion("c1", "value", "1", "<=", 10.0, 0.0, "dummy", optional)
    measurement = verifier.Measurement("c1", None, None, None, 0.0, reason)
    return verifier.evaluate(criterion, measurement)


def _reason(lock_sha: str) -> str:
    with pytest.raises(packs_env.PacksEnvError) as caught:
        packs_env.resolve(_token(lock_sha))
    return caught.value.reason


@pytest.mark.parametrize(("agent", "tty"), [(True, True), (False, False)])
def test_installer_refuses_agents_and_non_tty(
    monkeypatch: pytest.MonkeyPatch, packs: Path, agent: bool, tty: bool
) -> None:
    for name in ("CLAUDECODE", "OPENCODE"):
        monkeypatch.delenv(name, raising=False)
    if agent:
        monkeypatch.setenv("CLAUDECODE", "1")
    stdin = io.StringIO("")
    stdin.isatty = lambda: tty  # type: ignore[method-assign]
    monkeypatch.setattr(sys, "stdin", stdin)

    def never(*_args: object, **_kwargs: object) -> None:
        pytest.fail("installer ran")

    monkeypatch.setattr(INSTALLER, "install", never)
    assert INSTALLER.main([str(packs)]) == 2


def test_install_writes_manifest_with_lock_hash(packs: Path, tmp_path: Path) -> None:
    uv = FakeUv()
    home, lock_sha = _install(packs, uv)
    assert home == tmp_path / "data" / "packs-env" / lock_sha[:16]
    lines = (home / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    assert lines[0] == f"lock {lock_sha}"
    assert any(line.endswith("  uv.lock") for line in lines)
    assert any(line.endswith("  venv/Lib/c5t.verification.packs.common.py") for line in lines)
    ((argv, kwargs),) = uv.calls
    assert {"sync", "--frozen", "--no-editable", "--no-dev"} <= set(argv)
    assert kwargs["cwd"] == packs
    assert kwargs["env"]["UV_PROJECT_ENVIRONMENT"] == str(home / "venv")


def test_resolver_returns_venv_python_when_hashes_match(packs: Path) -> None:
    home, lock_sha = _install(packs)
    assert packs_env.resolve(_token(lock_sha)) == str(packs_env.venv_python(home))
    assert packs_env.resolve("{python}") is None


@pytest.mark.parametrize(
    ("optional", "expected"), [(False, verifier.INDETERMINATE), (True, verifier.SKIPPED)]
)
def test_deleted_env_fails_or_skips_when_optional(
    packs: Path, optional: bool, expected: str
) -> None:
    home, lock_sha = _install(packs)
    packs_env.venv_python(home).unlink()
    reason = _reason(lock_sha)
    assert reason == packs_env.MISSING
    assert _verdict(reason, optional=optional) == expected
    if not optional:
        measurement = verifier.Measurement("c1", None, None, None, 0.0, reason)
        assert verifier.aggregate([verifier.CriterionResult("c1", expected, measurement)]) == "FAIL"


def test_never_installed_env_is_missing(packs: Path) -> None:
    assert _reason("0" * 64) == packs_env.MISSING


@pytest.mark.parametrize("where", ["stored_lock", "manifest_lock"])
def test_changed_lock_fails_even_when_optional(packs: Path, where: str) -> None:
    home, lock_sha = _install(packs)
    if where == "stored_lock":
        (home / "uv.lock").write_text("version = 2\n", encoding="utf-8")
    else:
        manifest = home / "MANIFEST.sha256"
        text = manifest.read_text(encoding="utf-8").replace(lock_sha, "f" * 64, 1)
        manifest.write_text(text, encoding="utf-8")
    reason = _reason(lock_sha)
    assert reason == packs_env.MISMATCH
    assert _verdict(reason, optional=True) == verifier.INDETERMINATE


@pytest.mark.parametrize("change", ["edit", "extra"])
def test_tampered_venv_is_mismatch(packs: Path, change: str) -> None:
    home, lock_sha = _install(packs)
    lib = home / "venv" / "Lib"
    if change == "edit":
        (lib / "c5t.verification.packs.common.py").write_text("X = 2\n", encoding="utf-8")
    else:
        (lib / "evil.pth").write_text("import os\n", encoding="utf-8")
    assert _reason(lock_sha) == packs_env.MISMATCH


def test_malformed_placeholder_is_mismatch() -> None:
    with pytest.raises(packs_env.PacksEnvError) as caught:
        packs_env.resolve("{packs_python:ABC}")
    assert caught.value.reason == packs_env.MISMATCH


def test_failed_reinstall_keeps_the_old_env(packs: Path) -> None:
    home, lock_sha = _install(packs)
    with pytest.raises(subprocess.CalledProcessError):
        _install(packs, FakeUv(fail=True))
    assert packs_env.resolve(_token(lock_sha)) == str(packs_env.venv_python(home))
    assert [p.name for p in home.parent.iterdir()] == [home.name]


class VenvUv(FakeUv):
    """A real (pip-less) venv, so the verifier can actually run the packs python."""

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kwargs))
        venv = kwargs["env"]["UV_PROJECT_ENVIRONMENT"]
        base = getattr(sys, "_base_executable", sys.executable)
        run_tool([base, "-m", "venv", "--without-pip", venv], check=True)
        return subprocess.CompletedProcess(argv, 0)


# value 1 (PASS) only when the child really runs inside the packs env, else 99 (FAIL).
PAYLOAD = (
    "import json, sys; "
    "print(json.dumps({'value': 1 if 'packs-env' in sys.prefix else 99, 'unit': '1'}))"
)


@pytest.mark.parametrize("optional", [False, True])
def test_verifier_runs_the_pinned_env_and_skips_only_optional_when_deleted(
    packs: Path, tmp_path: Path, optional: bool
) -> None:
    home, lock_sha = _install(packs, VenvUv())
    criterion = verifier.Criterion("c1", "value", "1", "<=", 10.0, 0.0, "packs", optional)
    spec = verifier.VerifierSpec((_token(lock_sha), "-c", PAYLOAD), 60.0)
    roots = {"base_root": tmp_path, "artifacts_root": tmp_path}
    ok = verifier.measure(criterion, spec, **roots)
    assert (ok.reason, verifier.evaluate(criterion, ok)) == ("", verifier.PASS)
    shutil.rmtree(home / "venv")
    gone = verifier.measure(criterion, spec, **roots)
    assert gone.reason == packs_env.MISSING
    expected = verifier.SKIPPED if optional else verifier.INDETERMINATE
    assert verifier.evaluate(criterion, gone) == expected
    # plan F1 "venv do pack apagado => FAIL": the run fails unless an optional check skips
    rows = [verifier.CriterionResult("c1", expected, gone)]
    if not optional:
        assert verifier.aggregate(rows) == verifier.FAIL
