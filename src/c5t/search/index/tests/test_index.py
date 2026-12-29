"""Build, find and stale checks on the stand-in PC."""

from __future__ import annotations

import json
import os

import pytest

from c5t.search.index import build, lookup, stale
from c5t.search.index.cli import main
from c5t.search.index.config import ConfigError, load
from c5t.search.index.scope import Scope


def test_scope_bars_secrets_and_folders():
    scope = Scope(("private/**",))
    assert scope.denied("Rover/.env")
    assert scope.denied("a/id_rsa")
    assert scope.denied("x/.ssh/config")
    assert scope.denied("c5t-decoy/bait.md")
    assert scope.denied("private/a.md") == "config deny private/**"
    assert scope.denied("Rover/telemetry.md") is None
    assert scope.denied("core/tokens.py") is None


def test_build_keeps_secrets_out(cfg):
    data = build.build(cfg, "pc", now="2026-12-23T00:00:00+00:00")
    text = "".join(p.read_text("utf-8") for p in (cfg.index_dir / "pc").rglob("*.json"))
    for bad in (".env", "deploy.pem", ".ssh", "c5t-decoy", "OpenCode.txt", "not-a-real-key"):
        assert bad not in text
    folders = {(r["root"], r["folder"]) for r in data["folders"]}
    assert ("Root", "Rover") in folders and ("Code", "c5t-core") in folders
    assert ("Root", "_meta") not in folders
    assert (cfg.index_dir / "pc" / "00_index.md").read_text("utf-8").startswith("# pc index map")


def test_git_commit_recorded(cfg):
    data = build.build(cfg, "pc")
    row = next(r for r in data["folders"] if r["folder"] == "c5t-core")
    assert row["git_commit"] and len(row["git_commit"]) == 40


def test_project_layer_answers_first(cfg):
    build.build(cfg, "project")
    build.build(cfg, "pc")
    hit = lookup.find(cfg, "FX-RC claim time constant")
    assert hit["found"] and hit["layer"] == "L3 project"
    assert hit["file"] == "Base-B.md" and hit["unit"] == "line" and hit["at"] == 3
    assert hit["state"] == "CURRENT"


def test_pc_layer_finds_pdf_page(cfg):
    pytest.importorskip("pypdfium2")  # an extra; a core-only install has no PDF reader
    build.build(cfg, "project")
    build.build(cfg, "pc")
    hit = lookup.find(cfg, "percent overshoot second order zeta")
    assert hit["layer"] == "RAM whole PC" and hit["file"] == "Livros/ogata.pdf"
    assert hit["unit"] == "page" and hit["at"] == 2
    assert [s.get("layer") for s in hit["steps"] if "layer" in s] == ["L3 project", "RAM whole PC"]


def test_weak_project_hit_loses_to_pc(cfg, pc):
    (pc / "Project" / "notes.md").write_text("# Notes\n\nOvershoot mentioned once.\n")
    build.build(cfg, "project")
    build.build(cfg, "pc")
    hit = lookup.find(cfg, "percent overshoot second order zeta", log=False)
    assert hit["layer"] == "RAM whole PC"


def test_finds_python_function(cfg):
    build.build(cfg, "pc")
    hit = lookup.find(cfg, "cutoff_frequency filter")
    assert hit["file"] == "c5t-core/tools/filter.py" and hit["title"] == "cutoff_frequency"


def test_not_found_below_cutoff(cfg):
    build.build(cfg, "project")
    build.build(cfg, "pc")
    hit = lookup.find(cfg, "quantum chromodynamics lattice gauge")
    assert not hit["found"] and "ask the owner" in hit["next"]


def test_same_question_same_answer(cfg):
    build.build(cfg, "pc", now="t")
    a = lookup.find(cfg, "CAN bus logging", log=False)
    b = lookup.find(cfg, "CAN bus logging", log=False)
    assert a == b and a["query_id"]


def test_log_written(cfg):
    build.build(cfg, "pc")
    lookup.find(cfg, "CAN bus logging")
    line = json.loads((cfg.index_dir / "queries.jsonl").read_text("utf-8").splitlines()[-1])
    assert line["question"] == "CAN bus logging" and line["steps"]


def test_changed_file_is_stale(cfg, pc):
    build.build(cfg, "pc")
    target = pc / "Root" / "Rover" / "telemetry.md"
    target.write_text("# Rover telemetry\n\nCAN bus logging at 1 Mbit/s.\n")
    os.utime(target, ns=(1, 1))
    hit = lookup.find(cfg, "CAN bus logging Rover", log=False)
    assert hit["state"] == "STALE"
    (pc / "Root" / "Rover" / "new.md").write_text("# New\n")
    (pc / "Root" / "School" / "networks" / "homework3.txt").unlink()
    report = stale.check(cfg, "pc")
    assert report["stale"] == ["Root:Rover/telemetry.md"]
    assert report["missing"] == ["Root:School/networks/homework3.txt"]
    assert report["new"] == ["Root:Rover/new.md"] and not report["clean"]


def test_clean_after_build(cfg):
    build.build(cfg, "pc")
    assert stale.check(cfg, "pc")["clean"]


def test_tampered_index_flagged(cfg):
    build.build(cfg, "pc")
    index = next((cfg.index_dir / "pc" / "folders").glob("Root__Rover.json"))
    index.write_text(index.read_text("utf-8").replace("500", "250"))
    assert stale.check(cfg, "pc")["index_changed"] == ["Root__Rover.json"]
    hit = lookup.find(cfg, "CAN bus logging Rover", log=False)
    assert any(s.get("sha_ok") is False for s in hit["steps"])


def test_denied_entry_never_answered(cfg):
    build.build(cfg, "pc")
    index = cfg.index_dir / "pc" / "folders" / "Root__Rover.json"
    data = json.loads(index.read_text("utf-8"))
    data["entries"][0]["path"] = "Rover/.env"
    index.write_text(json.dumps(data))
    hit = lookup.find(cfg, "CAN bus logging Rover", log=False)
    assert hit.get("file") != "Rover/.env"


def test_big_file_not_read(cfg, pc):
    big = pc / "Root" / "Rover" / "video.bin"
    big.write_bytes(b"\0" * 2048)
    small = load(pc / "index.toml")
    object.__setattr__(small, "max_bytes", 1024)
    build.build(small, "pc")
    data = json.loads((cfg.index_dir / "pc" / "folders" / "Root__Rover.json").read_text("utf-8"))
    entry = next(e for e in data["entries"] if e["path"] == "Rover/video.bin")
    assert entry["sha256"] == "" and "size limit" in entry["note"]


def test_bib_title(cfg):
    build.build(cfg, "project")
    hit = lookup.find(cfg, "Modern Control Engineering ogata2010", log=False)
    assert hit["file"] in {"refs.bib", "sources.toml"}


def test_config_errors(tmp_path):
    bad = tmp_path / "index.toml"
    bad.write_text("[project]\nroot = 'x'\n")
    with pytest.raises(ConfigError):
        load(bad)
    bad.write_text("[index]\ndir = 'x'\nfolder_depth = 3\n")
    with pytest.raises(ConfigError):
        load(bad)
    with pytest.raises(ConfigError):
        load(tmp_path / "missing.toml")


def test_cli(pc, capsys):
    conf = str(pc / "index.toml")
    assert main(["--config", conf, "build"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["pc"]["files"] >= 5 and out["project"]["files"] == 3
    assert main(["--config", conf, "find", "slow start congestion window"]) == 0
    assert json.loads(capsys.readouterr().out)["file"] == "School/networks/homework3.txt"
    assert main(["--config", conf, "find", "zzz qqq", "--no-log"]) == 1
    capsys.readouterr()
    assert main(["--config", conf, "stale"]) == 0
    capsys.readouterr()
    assert main(["--config", conf, "map", "--layer", "project"]) == 0
    assert "project index map" in capsys.readouterr().out
    assert main(["--config", str(pc / "nope.toml"), "map"]) == 2


def test_pdf_without_pypdfium2(cfg, monkeypatch):
    import builtins

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "pypdfium2":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    build.build(cfg, "pc")
    data = json.loads((cfg.index_dir / "pc" / "folders" / "D__Livros.json").read_text("utf-8"))
    pdf = next(e for e in data["entries"] if e["path"].endswith(".pdf"))
    assert "pypdfium2 missing" in pdf["note"] and pdf["sha256"]
