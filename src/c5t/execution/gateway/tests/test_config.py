"""Tests for reading gateway.toml and refusing unsafe or broken settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.execution.gateway import config as cfgmod
from c5t.execution.gateway.tests.conftest import EXAMPLE, config_text, make_config


def _load_with(tmp_path: Path, old: str, new: str) -> cfgmod.Config:
    path = tmp_path / "g.toml"
    text = config_text()
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return cfgmod.load(path)


def test_example_file_loads() -> None:
    config = cfgmod.load(EXAMPLE)
    assert config.alias == "c5t/auto"
    assert config.adapter.name == "pi"
    assert config.min_context() == 128000
    assert "cloud" in config.helpers


def test_paths_are_relative_to_the_config_file(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    assert config.receipts == tmp_path / "receipts" / "calls.jsonl"
    assert config.workdir == tmp_path / "."
    assert config.min_context() == 64000
    assert config.model_names() == ("small", "big")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('alias = "c5t/auto"', 'alias = "c5t/auto"\nhost = "0.0.0.0"', "loopback"),
        ("http://127.0.0.1:8080/v1", "http://10.0.0.5:8080/v1", "loopback"),
        ("http://127.0.0.1:8080/v1", "ftp://127.0.0.1/v1", "http or https"),
        ('model = "tev1-4b"', 'model = "tev1-4b"\napi_key_env = "sk-abc123"', "NAME"),
        ('FAKE_EXTRA = "from-config"', 'MY_API_KEY = "x"', "secret"),
        ('"{prompt}"]', '"p"]', "{prompt}"),
        ('default_model = "small"', 'default_model = "nope"', "default_model"),
        ('model = "big"\n\n[helpers', 'model = "huge"\n\n[helpers', "rule model"),
        ('alias = "c5t/auto"', 'alias = "small"', "alias"),
        ('pattern = "(?i)^/big\\\\b"', 'pattern = "(unclosed"', "compile"),
        ('adapter = "fake"', 'adapter = "missing"', "has no"),
        ("[helpers.cloud]", "[helpers.Bad_Name]", "lowercase"),
        ("[helpers.cloud]", '[helpers.cloud]\nkind = "rpc"', "not known"),
        ("context = 64000", "context = 0", "positive"),
        ('name = "big"', 'name = "small"', "unique"),
        ('"--model", "{model}", "{prompt}"]', '"--no-extensions", "{prompt}"]', "scope hook"),
        ('"--model", "{model}", "{prompt}"]', '"--yolo", "{prompt}"]', "scope hook"),
        ("[worker.adapters.fake]", '[worker.adapters.fake]\noutput = "xml"', "output"),
    ],
)
def test_bad_configs_are_refused(tmp_path: Path, old: str, new: str, message: str) -> None:
    with pytest.raises(cfgmod.ConfigError, match=message):
        _load_with(tmp_path, old, new)


def test_missing_tables_and_files(tmp_path: Path) -> None:
    with pytest.raises(cfgmod.ConfigError, match="cannot read"):
        cfgmod.load(tmp_path / "nope.toml")
    with pytest.raises(cfgmod.ConfigError, match=r"\[gateway\]"):
        cfgmod.parse({}, tmp_path)
    with pytest.raises(cfgmod.ConfigError, match="at least one"):
        cfgmod.parse({"gateway": {}, "worker": {}, "router": {}}, tmp_path)


def test_router_model_is_required(tmp_path: Path) -> None:
    with pytest.raises(cfgmod.ConfigError, match=r"router\.model"):
        _load_with(tmp_path, 'model = "tev1-4b"', 'model = ""')
