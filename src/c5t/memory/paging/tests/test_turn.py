"""A whole turn: route, page in, serve the model, log; changed notes leave; best page first."""

import json

from c5t.memory.paging.addresses import AddressTable
from c5t.memory.paging.cache import L1Cache
from c5t.memory.paging.policies import make
from c5t.memory.paging.turn import Pager


def test_a_turn_pages_in_what_the_question_needs(store) -> None:
    pager = Pager(store, L1Cache(400, make("heat")))
    routed = pager.start("why did the belt slip on the pulley?")
    assert routed["route"] == "memory"
    table = AddressTable(store)
    need = table.of("belt-0001").vaddr
    assert pager.need(need) is True  # ready before the model asked
    line = pager.end("why did the belt slip on the pulley?")
    assert line["used"] == [table.of("belt-0001").label]
    assert any(e["page"] == table.of("belt-0001").label and e["in"] for e in line["paged"])
    assert pager.render().startswith(f"[{table.of('belt-0001').label}]")
    json.dumps(line)  # the log line is plain JSON


def test_a_note_that_went_stale_leaves_l1(store) -> None:
    pager = Pager(store, L1Cache(400, make("lru")))
    pager.start("battery pack voltage sag under load")
    vaddr = AddressTable(store).of("pack-0001").vaddr
    assert vaddr in pager.cache.resident
    pager.end()
    store.mark_items_stale(["pack-0001"])
    pager.start("ok")
    assert vaddr not in pager.cache.resident
    assert pager.need(vaddr) is False  # a stale page is not served


def test_an_address_in_the_turn_is_paged_in_by_rule(store) -> None:
    pager = Pager(store, L1Cache(400, make("heat")))
    label = AddressTable(store).of("pack-0003").label if AddressTable(store).sync() else ""
    assert pager.start(f"show {label}")["route"] == "memory"
    assert AddressTable(store).of("pack-0003").vaddr in pager.cache.resident


def test_stable_layout_keeps_earlier_pages_first(store) -> None:
    pager = Pager(store, L1Cache(2000, make("heat")))
    table = AddressTable(store)
    pager.start("battery pack voltage sag under load")
    pager.end()
    first = pager.render("stable")
    pager.start("belt slip on the pulley clamp force")
    second = pager.render("stable")
    assert second.startswith(first)  # what was there stays in front, new pages come after
    assert pager.render().startswith(f"[{table.of('belt-0001').label}]")  # best-first differs


def test_one_turn_per_command_continues_the_same_pager(store, tmp_path, capsys) -> None:
    from c5t.memory.paging import cli
    from c5t.memory.store.config import load_config
    from c5t.memory.store.store import MemoryStore

    cfg = tmp_path / "memory.toml"
    cfg.write_text(f'[memory]\ndb = "{(tmp_path / "m.db").as_posix()}"\n', "utf-8")
    with MemoryStore(load_config(cfg)) as s:
        s.add_many(store.items())
    kept, l1 = tmp_path / "pager.json", tmp_path / "l1.md"
    base = ["--config", str(cfg), "turn", "--state", str(kept), "--render", str(l1)]
    assert cli.main([*base, "--text", "belt slip on the pulley", "--need", "belt-0001"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["hits"] and "belt" in l1.read_text("utf-8")
    assert json.loads(kept.read_text("utf-8"))["turn"] == 1
    assert cli.main([*base, "--text", "belt slip again", "--need", "belt-0001"]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["turn"] == 2 and again["stats"]["hits"] == 2  # carried on from the first call
