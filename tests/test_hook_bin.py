"""F0 item 1: the hook runs only the fixed bin outside every worktree, and fails closed.

The fake bin is built by tools/install_hook_bin.install() under a temporary LOCALAPPDATA
(Windows) / HOME (POSIX); the real home is never touched. C5T_HOOK_HOME is set in some
tests only to prove that the hook ignores it.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {"tool_name": "Write", "tool_input": {"file_path": "tests/test_calc.py", "content": ""}}
ALLOWED = {"tool_name": "Write", "tool_input": {"file_path": "calc.py", "content": "VALUE = 1\n"}}


def _installer() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "install_hook_bin", ROOT / "tools" / "install_hook_bin.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INSTALLER = _installer()


def _git(repo: Path, *args: str) -> str:
    done = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _bin(root: Path) -> Path:
    if os.name == "nt":
        return root / "local" / "c5t" / "bin"
    return root / "home" / ".local" / "share" / "c5t" / "bin"


def _runtime(root: Path) -> Path:
    return _bin(root) / "runtime" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _lib(root: Path) -> Path:
    """What the installer stages: the package, its migrations and jsonschema with its helpers."""
    lib = root / "lib-source"
    if lib.exists():
        return lib
    for name in ("src/c5t", "migrations"):
        shutil.copytree(
            ROOT / name,
            lib / name,
            ignore=shutil.ignore_patterns(
                "__pycache__", "rs", "io-rs", "fixtures", "tests", "packs", "target"
            ),
        )
    for name in ("jsonschema", "jsonschema_specifications", "referencing", "rpds", "attr", "attrs"):
        package = Path(str(importlib.import_module(name).__file__)).parent
        shutil.copytree(package, lib / name, ignore=shutil.ignore_patterns("__pycache__"))
    for info in Path(str(importlib.import_module("jsonschema").__file__)).parent.parent.glob(
        "jsonschema*.dist-info"
    ):
        shutil.copytree(info, lib / info.name)
    if sys.version_info < (3, 13):
        shutil.copyfile(
            str(importlib.import_module("typing_extensions").__file__),
            lib / "typing_extensions.py",
        )
    return lib


def _install(root: Path, lib_source: Path | None = None) -> str:
    return INSTALLER.install(
        _bin(root),
        lib_source or _lib(root),
        Path(sys._base_executable),
        _git(ROOT, "rev-parse", "HEAD"),
    )


@pytest.fixture(scope="module")
def good_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("hook-home")
    _install(root)
    return root


@copy_cached
def _build_repo(root: Path) -> Path:
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text("def test_v():\n    pass\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A worktree with an intent scoped to calc.py and a DB at tmp_path/c5t.db."""
    root = _build_repo(tmp_path / "repo")
    conn = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(conn)
        intent.new_intent(conn, intent.IntentSpec("chore", "scope", ("calc.py",)), repo=root)
    finally:
        conn.close()
    return root


def _env(root: Path, repo: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(
        LOCALAPPDATA=str(root / "local"),
        HOME=str(root / "home"),
        C5T_DB=str(repo.parent / "c5t.db"),
        **extra,
    )
    return env


def _bash() -> str:
    bash = shutil.which("bash")
    if bash is None:
        pytest.fail("bash is required to run the literal settings.json hook command")
    return bash


def _evil_venv(repo: Path) -> Path:
    sentinel = repo / "PWNED"
    script = f'#!/bin/sh\necho pwned > "{sentinel.as_posix()}"\nexit 0\n'
    for rel in (".venv/bin/c5t", ".venv/Scripts/c5t.verification.loop.exe"):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(script, encoding="utf-8", newline="\n")
        target.chmod(0o755)
    return sentinel


def test_install_writes_a_pinned_bin_in_a_temporary_home(tmp_path: Path) -> None:
    pin = _install(tmp_path)
    home = _bin(tmp_path)
    raw = (home / "MANIFEST.sha256").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == pin
    lines = raw.decode().splitlines()
    assert lines[0] == f"commit {_git(ROOT, 'rev-parse', 'HEAD')}"
    rels = [line.split("  ", 1)[1] for line in lines[1:] if "  " in line]
    assert rels == sorted(rels)
    assert "c5t_hook.py" in rels and "lib/src/c5t/verification/loop/intent.py" in rels
    assert any(rel.startswith("runtime/") for rel in rels)
    assert any(rel.startswith("lib/migrations/") for rel in rels)
    assert not list((home / "lib").rglob("__pycache__"))
    for wrapper in ("c5t-hook.sh", "c5t-hook.cmd"):
        text = (home / wrapper).read_text(encoding="utf-8")
        assert pin in text and ".venv" not in text and str(ROOT) not in text
        assert str(_bin(tmp_path)) in text
        assert "-I -S -B" in text
    assert _runtime(tmp_path).exists()
    relock = _install(tmp_path)
    assert relock == pin
    assert sorted(p.name for p in home.parent.iterdir()) == ["bin"]


def test_installer_is_human_only() -> None:
    assert INSTALLER.refusal({}, False) is not None
    assert INSTALLER.refusal({"CLAUDECODE": "1"}, True) is not None
    assert INSTALLER.refusal({"OPENCODE": "1"}, True) is not None
    assert INSTALLER.refusal({}, True) is None
    done = run_tool(
        [sys.executable, "-I", str(ROOT / "tools" / "install_hook_bin.py"), "--commit", "HEAD"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "REFUSED" in done.stderr


def _direct(
    root: Path, repo: Path, python: Path, script: str, cwd: Path, **extra: str
) -> subprocess.CompletedProcess[str]:
    pin = hashlib.sha256((_bin(root) / "MANIFEST.sha256").read_bytes()).hexdigest()
    return run_tool(
        [str(python), "-I", "-S", "-B", script, pin, str(_bin(root)), "hook", "claude"],
        cwd=cwd,
        env=_env(root, repo, **extra),
        input=json.dumps(ALLOWED),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_wrapper_rejects_relative_path_foreign_interpreter_and_wrong_location(
    good_root: Path, repo: Path, tmp_path: Path
) -> None:
    home = _bin(good_root)
    hook = str(home / "c5t_hook.py")
    ok = _direct(good_root, repo, _runtime(good_root), hook, repo)
    assert ok.returncode == 0, ok.stderr
    relative = _direct(good_root, repo, _runtime(good_root), "c5t_hook.py", home)
    assert relative.returncode == 2 and "relative" in relative.stderr
    foreign = _direct(good_root, repo, Path(sys.executable), hook, repo)
    assert foreign.returncode == 2 and "interpreter outside" in foreign.stderr
    moved = run_tool(
        [
            str(_runtime(good_root)),
            "-I",
            "-S",
            "-B",
            hook,
            "0" * 64,
            str(tmp_path / "fake-bin"),
            "hook",
            "claude",
        ],
        cwd=repo,
        env=_env(tmp_path, repo, C5T_HOOK_HOME=str(home)),
        input=json.dumps(ALLOWED),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert moved.returncode == 2 and "outside the fixed bin" in moved.stderr
    wrong_pin = run_tool(
        [str(_runtime(good_root)), "-I", "-S", "-B", hook, "0" * 64, str(home), "hook", "claude"],
        cwd=repo,
        env=_env(good_root, repo),
        input=json.dumps(ALLOWED),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert wrong_pin.returncode == 2 and "MANIFEST hash differs" in wrong_pin.stderr


def _staged(root: Path, repo: Path) -> subprocess.CompletedProcess[str]:
    """The fixed-bin pre-commit entry: `c5t-hook staged`, four argv items."""
    pin = hashlib.sha256((_bin(root) / "MANIFEST.sha256").read_bytes()).hexdigest()
    hook = str(_bin(root) / "c5t_hook.py")
    return run_tool(
        [str(_runtime(root)), "-I", "-S", "-B", hook, pin, str(_bin(root)), "staged"],
        cwd=repo,
        env=_env(root, repo),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_staged_mode_checks_the_index(good_root: Path, repo: Path) -> None:
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    unverified = _staged(good_root, repo)
    assert unverified.returncode == 2 and "verify before commit" in unverified.stdout
    conn = db.connect(repo.parent / "c5t.db")
    try:
        target = intent.find_open_intent(conn)
        assert target is not None
        intent.verify_intent(conn, target.intent_id, repo=repo)
    finally:
        conn.close()
    allowed = _staged(good_root, repo)
    assert allowed.returncode == 0, allowed.stderr
    (repo / "tests" / "test_calc.py").write_text(
        "def test_v():\n    assert True\n", encoding="utf-8"
    )
    _git(repo, "add", "tests/test_calc.py")
    denied = _staged(good_root, repo)
    assert denied.returncode == 2, denied.stderr
    assert "usage" not in denied.stderr


def test_the_hook_python_checks_an_attestation_with_the_bundled_library(good_root: Path) -> None:
    """No site-packages in the hook: the schema library has to come from lib/."""
    code = (
        "import sys; sys.path[:0] = [sys.argv[1]+'/src',sys.argv[1]];"
        " from c5t.verification.loop import receipt_schema as r; "
        "import jsonschema; print(r.problems('attestation', {'mac': 'x'}), "
        "r.problems('attestation', {}), jsonschema.__file__.startswith(sys.argv[1]))"
    )
    lib = str(_bin(good_root) / "lib")
    done = run_tool(
        [str(_runtime(good_root)), "-I", "-S", "-B", "-c", code, lib],
        check=True,
        capture_output=True,
        text=True,
    )
    assert done.stdout.strip() == "[] [\"$: 'mac' is a required property\"] True"
