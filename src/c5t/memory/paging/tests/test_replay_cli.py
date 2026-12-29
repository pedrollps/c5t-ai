"""The replay is repeatable and the command line runs a session from a file."""

import json

from c5t.memory.paging.cli import main
from c5t.memory.paging.replay import SETUPS, run
from c5t.memory.paging.workload import reading, session

QUESTIONS = [
    {"q": "belt slip on the pulley clamp force", "gold": ["belt-0001"]},
    {"q": "battery pack voltage sag", "gold": ["pack-0001"]},
    {"q": "cell balancing pack voltage", "gold": ["pack-0002"]},
    {"q": "who won the 1970 world cup", "gold": None},
]


def test_same_session_same_numbers(store) -> None:
    ids = [i.id for i in store.items()]
    turns = session(QUESTIONS, ids, turns=40)
    assert turns == session(QUESTIONS, ids, turns=40)
    first = [run(store, turns, s, 200) for s in SETUPS]
    second = [run(store, turns, s, 200) for s in SETUPS]
    strip = lambda rows: [{k: v for k, v in r.items() if k != "ms_per_turn"} for r in rows]  # noqa: E731
    assert strip(first) == strip(second)
    by = {r["setup"]: r for r in first}
    assert by["pager + heat"]["first_use_ready"] > by["demand only, heat"]["first_use_ready"]


def test_reading_walks_through_pages(store) -> None:
    notes = [i.to_dict() for i in store.items()]
    turns = reading(notes, turns=12, jump=0.0)
    assert len(turns) == 12 and all(len(t.needs) == 1 for t in turns)


def test_cli_session(store, tmp_path, capsys) -> None:
    db = tmp_path / "m.db"
    cfg = tmp_path / "memory.toml"
    cfg.write_text(f'[memory]\ndb = "{db.as_posix()}"\n', "utf-8")
    from c5t.memory.store.config import load_config
    from c5t.memory.store.store import MemoryStore

    with MemoryStore(load_config(cfg)) as s:
        s.add_many(store.items())
    turns = tmp_path / "turns.jsonl"
    turns.write_text(json.dumps({"q": "belt slip pulley", "need": ["belt-0001"]}) + "\n", "utf-8")
    assert main(["--config", str(cfg), "session", str(turns), "--budget", "300", "--render"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["stats"]["hits"] == 1 and "[p0000" in out["l1"]
    assert main(["--config", str(cfg), "show", "p000001"]) == 0
    assert "belt" in json.loads(capsys.readouterr().out)["text"]
