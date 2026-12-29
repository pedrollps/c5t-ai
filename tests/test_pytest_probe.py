"""Test pytest probe, including prefixed modules skips none entry."""

from __future__ import annotations

import os
import sys
from types import ModuleType

import pytest

from c5t.verification.loop import pytest_probe


def test_prefixed_modules_skips_none_entry() -> None:
    key = "c5t_probe_none_test.blocked"
    sys.modules[key] = None
    try:
        origins = pytest_probe._prefixed_modules(frozenset({"c5t_probe_none_test"}))
        assert key not in origins
    finally:
        del sys.modules[key]


def test_module_record_uses_file_path() -> None:
    module = ModuleType("c5t_probe_file")
    module.__file__ = "somewhere/module.py"
    assert pytest_probe._module_record(module) == {
        "file": os.path.abspath("somewhere/module.py"),
        "path": [],
    }


def test_module_record_without_file_or_path() -> None:
    assert pytest_probe._module_record(ModuleType("c5t_probe_empty")) == {
        "file": None,
        "path": [],
    }


@pytest.mark.parametrize("path", ["pkg", b"pkg"])
def test_module_record_rejects_string_path(path: str | bytes) -> None:
    module = ModuleType("c5t_probe_string_path")
    module.__path__ = path
    assert pytest_probe._module_record(module) == {"file": None, "path": []}


def test_module_record_normalizes_path_entries() -> None:
    module = ModuleType("c5t_probe_paths")
    module.__path__ = ["one", "two"]
    assert pytest_probe._module_record(module) == {
        "file": None,
        "path": [os.path.abspath("one"), os.path.abspath("two")],
    }


def test_module_record_bad_path_iterable() -> None:
    module = ModuleType("c5t_probe_bad_path")
    module.__path__ = 123
    assert pytest_probe._module_record(module) == {"file": None, "path": []}


def test_module_record_non_string_file_with_path() -> None:
    module = ModuleType("c5t_probe_non_string_file")
    module.__file__ = None
    module.__path__ = ["pkg"]
    assert pytest_probe._module_record(module) == {
        "file": None,
        "path": [os.path.abspath("pkg")],
    }


def test_declared_names_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("C5T_PROBE_PACKAGES", raising=False)
    assert pytest_probe._declared_names() == frozenset()


def test_declared_names_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_PROBE_PACKAGES", "{")
    assert pytest_probe._declared_names() == frozenset()


def test_declared_names_non_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_PROBE_PACKAGES", "{}")
    assert pytest_probe._declared_names() == frozenset()


def test_declared_names_filters_mixed_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_PROBE_PACKAGES", '["c5t", "", 123, "pkg"]')
    assert pytest_probe._declared_names() == frozenset({"c5t", "pkg"})
