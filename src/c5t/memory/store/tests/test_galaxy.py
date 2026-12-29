"""The memory galaxy: shelves give hints, only confirmed items count; attention picks verbatim."""

from __future__ import annotations

import json
import sys

import pytest

from c5t.memory.store import attention, embedders, galaxy
from c5t.memory.store.attention import StandInChooser, TevChooser, attend
from c5t.memory.store.cli import run
from c5t.memory.store.embedders import HashEmbedder, LlamaEmbedder, make_embedder
from c5t.memory.store.galaxy import Galaxy, shelves_for
from c5t.memory.store.items import ItemStatus
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import SMALL, item
from c5t.memory.store.tests.test_config_cli import write_config

MORE = [
    item("SRC-1", "Belt re-engage takes 0.45 s on the bench rig after DRIVE.", kind="source"),
    item("SRC-2", "Clutch engagement speed depends on belt tension.", kind="source"),
    item(
        "OLD-1",
        "Overshoot was 12 percent in 2025.",
        status=ItemStatus.SUPERSEDED,
        source="decision",
        superseded_by="ADR-0102",
    ),
]


@pytest.fixture
def sky(tmp_path):
    store = MemoryStore()
    store.add_many([*SMALL, *MORE])
    sky = Galaxy(store, HashEmbedder(), shelves=3, hint_k=5)
    assert sky.build() == {"items": 7, "shelves": 3, "embedder": "hash-256"}
    return sky


def test_hints_point_and_only_confirmed_items_count(sky) -> None:
    found = sky.find("How long does the belt re-engage take after DRIVE?")
    assert found["hints"] and all("near" in h for h in found["hints"])
    assert next(c["id"] for c in found["confirmed"]) == "SRC-1"
    assert all(c["coverage"] > 0 for c in found["confirmed"])
    assert "OLD-1" not in {c["id"] for c in found["confirmed"]}
    sky.store._replace(sky.store.get("SRC-1"), ItemStatus.STALE)  # gone stale: never confirmed
    assert "SRC-1" not in {c["id"] for c in sky.find("belt re-engage DRIVE")["confirmed"]}


def test_a_changed_text_needs_a_rebuild(sky) -> None:
    row = sky.hints("belt re-engage")[0]
    assert sky._confirm("belt re-engage", row["id"], "sha256:old") is None
    assert sky._confirm("belt re-engage", "NOPE", None) is None


def test_without_sqlite_vec_and_sklearn_the_answers_hold(sky, monkeypatch) -> None:
    with_both = sky.find("belt re-engage DRIVE")
    monkeypatch.setitem(sys.modules, "sqlite_vec", None)
    monkeypatch.setitem(sys.modules, "sklearn.cluster", None)
    assert [c["id"] for c in sky.find("belt re-engage DRIVE")["confirmed"]] == [
        c["id"] for c in with_both["confirmed"]
    ]
    labels = shelves_for(HashEmbedder().embed(["a b", "a b c", "x y", "x y z"]), 2)
    assert labels == shelves_for(HashEmbedder().embed(["a b", "a b c", "x y", "x y z"]), 2)
    assert len(set(labels)) == 2


def test_empty_memory_builds_nothing() -> None:
    assert Galaxy(MemoryStore(), HashEmbedder()).build()["items"] == 0
    assert Galaxy(MemoryStore(), HashEmbedder()).find("anything")["confirmed"] == []


def test_attention_lets_in_whole_items_and_logs_why(sky, tmp_path) -> None:
    log = tmp_path / "attention.jsonl"
    out = attend(sky, "belt re-engage after DRIVE", 30, StandInChooser(), log)
    first = out["let_in"][0]
    assert first["id"] == "SRC-1" and first["text"] == sky.store.get("SRC-1").text
    assert first["why"].startswith("confirmed")
    line = json.loads(log.read_text("utf-8").splitlines()[0])
    assert line["let_in"][0]["id"] == "SRC-1" and "text" not in line["let_in"][0]
    assert set(line["left_out"]) and line["chooser"] == "stand-in"
    tight = attend(sky, "belt re-engage after DRIVE", 1, StandInChooser())
    assert tight["let_in"] == [] and "SRC-1" in tight["left_out"]
    loose = attend(sky, "belt re-engage after DRIVE", 10_000, StandInChooser())
    assert any(not r["confirmed"] and r["why"].startswith("hint") for r in loose["let_in"])


class _Answer:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *_a: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()


def test_local_model_hooks_only_pick_from_the_list(sky, monkeypatch) -> None:
    pick = {
        "pick": [
            {"id": "SRC-1", "why": "the turn asks for it"},
            {"id": "MADE-UP", "why": "not in the list"},
        ]
    }
    answers = {
        "/v1/chat/completions": {"choices": [{"message": {"content": json.dumps(pick)}}]},
        "/v1/embeddings": {
            "data": [{"index": 1, "embedding": [0.0, 2.0]}, {"index": 0, "embedding": [3.0, 4.0]}]
        },
    }

    def urlopen(request, timeout):
        return _Answer(next(v for k, v in answers.items() if request.full_url.endswith(k)))

    monkeypatch.setattr(attention.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(embedders.urllib.request, "urlopen", urlopen)
    out = attend(sky, "belt re-engage", 100, TevChooser("http://127.0.0.1:8081", "tev1"))
    assert [r["id"] for r in out["let_in"]] == ["SRC-1"] and out["chooser"] == "tev:tev1"
    assert LlamaEmbedder("http://127.0.0.1:8080/", "qwen3").embed(["a", "b"]) == [
        [0.6, 0.8],
        [0.0, 1.0],
    ]
    assert isinstance(
        make_embedder({"embedder": "llama", "base_url": "u", "model": "m"}), LlamaEmbedder
    )
    assert isinstance(
        attention.make_chooser({"chooser": "tev", "base_url": "u", "model": "m"}), TevChooser
    )
    assert galaxy.cosine([1.0, 0.0], [0.0, 1.0]) == 0.0


def test_command_line(tmp_path) -> None:
    cfg = write_config(tmp_path, "[galaxy]\nshelves = 2\n[attention]\nbudget_tokens = 50\n")
    items = tmp_path / "items.json"
    items.write_text(json.dumps({"items": [i.to_dict() for i in [*SMALL, *MORE]]}), "utf-8")
    run(["--config", cfg, "add", "--items", str(items)])
    assert run(["--config", cfg, "galaxy"])[0]["shelves"] == 2
    found, code = run(["--config", cfg, "find", "belt re-engage DRIVE"])
    assert code == 0 and found["confirmed"][0]["id"] == "SRC-1"
    out, code = run(
        ["--config", cfg, "attend", "belt re-engage DRIVE", "--log", str(tmp_path / "a.jsonl")]
    )
    assert code == 0 and out["budget"] == 50 and (tmp_path / "a.jsonl").exists()
    assert run(["--config", cfg, "attend", "belt", "--budget", "5"])[0]["budget"] == 5


def test_attend_says_which_shelf_each_let_in_note_is_on() -> None:
    from c5t.memory.store.attention import StandInChooser, attend
    from c5t.memory.store.config import MemoryConfig
    from c5t.memory.store.embedders import HashEmbedder
    from c5t.memory.store.galaxy import Galaxy
    from c5t.memory.store.items import MemoryItem
    from c5t.memory.store.store import MemoryStore

    with MemoryStore(MemoryConfig()) as store:
        store.add_many([MemoryItem("A1", "note", "belt slip on the pulley at high ratio")])
        galaxy = Galaxy(store, HashEmbedder(), shelves=1)
        galaxy.build()
        out = attend(galaxy, "belt slip pulley", 500, StandInChooser())
        assert [(r["id"], r["shelf"]) for r in out["let_in"]] == [("A1", 0)]
