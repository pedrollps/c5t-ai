"""Tests for memory settings and the c5t-memory command line."""

from __future__ import annotations

import json

import pytest

from c5t.memory.store.cli import main, run
from c5t.memory.store.config import ConfigError, MemoryConfig, load_config
from c5t.memory.store.tests.conftest import ROOT, SMALL, WORKFLOW


def write_config(tmp_path, extra: str = "") -> str:
    (tmp_path / "glossary.toml").write_bytes((WORKFLOW / "glossary.toml").read_bytes())
    path = tmp_path / "memory.toml"
    path.write_text(
        '[memory]\ndb = "db/memory.db"\nreceipts = "db/receipts.jsonl"\n'
        'glossary = "glossary.toml"\n' + extra,
        encoding="utf-8",
    )
    return str(path)


def test_example_config_loads(tmp_path) -> None:
    (tmp_path / "memory.toml").write_bytes((ROOT / "memory.example.toml").read_bytes())
    (tmp_path / "glossary.toml").write_bytes((WORKFLOW / "glossary.toml").read_bytes())
    cfg = load_config(tmp_path / "memory.toml")
    assert cfg.not_found_cutoff == 0.5
    assert cfg.vector_enabled is False
    assert cfg.db == (tmp_path / ".c5t" / "memory.db").resolve()
    assert len(cfg.glossary) == 17


@pytest.mark.parametrize(
    "extra",
    [
        "[lookup]\nnot_found_cutoff = 1.5\n",
        "[lookup]\ntop_k = 0\n",
        "[lookup]\nbogus = 1\n",
        "[other]\nx = 1\n",
        "[vector]\nenabled = true\n",
        "[context]\nl1_budget_tokens = -1\n",
    ],
)
def test_bad_configs(tmp_path, extra: str) -> None:
    with pytest.raises(ConfigError):
        load_config(write_config(tmp_path, extra))


def test_unreadable_config(tmp_path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "missing.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text("[memory]\ndb = 3\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)
    bad.write_text("memory = 3\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)


def test_cli_end_to_end(tmp_path) -> None:
    cfg = write_config(tmp_path)
    items = tmp_path / "items.json"
    items.write_text(json.dumps({"items": [it.to_dict() for it in SMALL]}), encoding="utf-8")
    assert run(["--config", cfg, "add", "--items", str(items)]) == ({"added": 5}, 0)
    out, code = run(["--config", cfg, "lookup", "What is the maximum peak overshoot?"])
    assert (code, out["layer"], out["hits"][0]["id"]) == (0, "L3", "ADR-0102")
    out, _ = run(["--config", cfg, "context", "--scope", "ratio_control"])
    assert out["ids"][0] == "DEAD-00"
    out, _ = run(
        ["--config", cfg, "promote", "--question", "q one", "--item", "EQ-01", "--source", "judge"]
    )
    assert out == {"promoted": True}
    assert run(["--config", cfg, "stale", "src/ratio.c"]) == ({"stale": ["DEAD-00"]}, 0)
    assert run(["--config", cfg, "verify"]) == ({"ok": True, "problems": []}, 0)
    receipts = tmp_path / "db" / "receipts.jsonl"
    receipts.write_text(receipts.read_text("utf-8") + "junk\n", encoding="utf-8")
    out, code = run(["--config", cfg, "verify"])
    assert (code, out["ok"]) == (1, False)


def test_cli_errors(tmp_path, capsys) -> None:
    assert run(["lookup", "x"])[1] == 2
    cfg = write_config(tmp_path)
    assert run(["--config", cfg, "add", "--items", str(tmp_path / "none.json")])[1] == 2
    no_receipts = tmp_path / "plain.toml"
    no_receipts.write_text('[memory]\ndb = "m.db"\n', encoding="utf-8")
    assert run(["--config", str(no_receipts), "verify"])[1] == 2
    assert main(["--config", cfg, "lookup", "ADR-9999"]) == 0
    assert json.loads(capsys.readouterr().out)["found"] is False


def test_cli_tune(tmp_path) -> None:
    args = [
        "tune",
        "--items",
        str(WORKFLOW / "items.json"),
        "--questions",
        str(WORKFLOW / "questions.json"),
        "--glossary",
        str(WORKFLOW / "glossary.toml"),
        "--cutoffs",
        "0.5,0.34",
    ]
    out, code = run(args)
    assert code == 0
    assert [r["overall"]["acc@1"] for r in out["runs"]] == [0.8, 0.8121]
    out, _ = run([*args, "--stem"])
    assert out["runs"][0]["coverage_stem"] is True
    assert run([*args[:-1], "x,y"])[1] == 2
    bad = tmp_path / "q.json"
    bad.write_text('[{"gold": null}]', encoding="utf-8")
    assert run(["tune", "--items", str(WORKFLOW / "items.json"), "--questions", str(bad)])[1] == 2
    bad.write_text('{"questions": 3}', encoding="utf-8")
    assert run(["tune", "--items", str(WORKFLOW / "items.json"), "--questions", str(bad)])[1] == 2


def test_memory_config_defaults() -> None:
    cfg = MemoryConfig()
    assert (cfg.not_found_cutoff, cfg.top_k, cfg.promote, cfg.db) == (0.5, 5, True, None)
