"""c5t-paging: memory notes as pages with stable addresses, cached in the working context.

    c5t-paging --config memory.toml addresses [--sync]       (the page table)
    c5t-paging --config memory.toml show p000042             (one page: file, page, hash, text)
    c5t-paging --config memory.toml session turns.jsonl [--budget 2400] [--policy heat]
               [--no-tune] [--prefetch] [--pin p000001,...] [--log paging.jsonl] [--render]
               [--tev http://127.0.0.1:8080]   (no --tev: a stand-in routes every turn to memory)
    c5t-paging --config memory.toml replay --questions q.json [--turns 400] [--budget 2400]
    c5t-paging --config memory.toml turn --state pager.json --text "..." [--need p000042,...]
               [--budget 2400] [--layout best-first|stable] [--render l1.md] [--tev URL]
                                    (one turn that continues the pager kept in --state)

A session file has one turn per line: {"q": "question", "need": ["p000042", "note-id"]}.
"need" is what the main model asks for after the pager ran (addresses or note ids).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from c5t.memory.store.config import ConfigError, load_config
from c5t.memory.store.store import MemoryStore

from . import state
from .addresses import AddressTable, label, parse
from .cache import L1Cache, PinError
from .policies import Heat, make
from .replay import SETUPS, run
from .router import StandIn, Tev
from .turn import Pager
from .workload import session


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-paging", description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="memory.toml (the store to page from)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("addresses", help="the page table").add_argument("--sync", action="store_true")
    sub.add_parser("show", help="one page").add_argument("address")
    run_ = sub.add_parser("session", help="run turns from a JSON-lines file")
    run_.add_argument("turns")
    run_.add_argument("--budget", type=int, default=2400, help="L1 tokens (default 2400)")
    run_.add_argument("--policy", default="heat", choices=["heat", "lru", "arc"])
    run_.add_argument("--no-tune", action="store_true", help="heat weights stay fixed")
    run_.add_argument("--prefetch", action="store_true", help="co-used and next pages")
    run_.add_argument("--pin", default="", help="addresses kept in L1, comma separated")
    run_.add_argument("--log", help="append one JSON line per turn here")
    run_.add_argument("--tev", help="llama.cpp server for tev1, e.g. http://127.0.0.1:8080")
    run_.add_argument("--tev-model", default="tev1")
    run_.add_argument("--render", action="store_true", help="print the final L1 block")
    one = sub.add_parser("turn", help="one turn; the pager is kept in --state between calls")
    one.add_argument("--state", required=True, help="JSON file the pager is kept in")
    one.add_argument("--text", required=True, help="what this turn is about")
    one.add_argument("--need", default="", help="pages the main model asks for, comma separated")
    one.add_argument("--budget", type=int, default=2400, help="L1 tokens for a new pager")
    one.add_argument("--layout", default="best-first", choices=["best-first", "stable"])
    one.add_argument("--render", help="write the L1 block (the pages' text) to this file")
    one.add_argument("--tev", help="llama.cpp server for tev1, e.g. http://127.0.0.1:8080")
    one.add_argument("--tev-model", default="tev1")
    rep = sub.add_parser("replay", help="score paging setups on a made-up session")
    rep.add_argument("--questions", required=True, help='{"questions": [{"q", "gold"}]}')
    rep.add_argument("--turns", type=int, default=400)
    rep.add_argument("--budget", type=int, default=2400)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config)
        with MemoryStore(config) as store:
            out = _command(args, store)
    except (ConfigError, PinError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _command(args: argparse.Namespace, store: MemoryStore) -> dict[str, Any]:
    table = AddressTable(store)
    if args.command == "addresses":
        synced = table.sync() if args.sync else {}
        pages = [
            {
                "page": p.label,
                "id": p.item_id,
                "file": p.file,
                "at": p.page,
                "tokens": p.tokens,
                "live": p.live,
            }
            for p in table.pages()
        ]
        return {"synced": synced, "pages": pages}
    if args.command == "show":
        return _show(table, args.address)
    if args.command == "session":
        return _session(args, store, table)
    if args.command == "turn":
        return _one_turn(args, store, table)
    questions = json.loads(Path(args.questions).read_text("utf-8"))["questions"]
    ids = [i.id for i in store.items()]
    turns = session(questions, ids, args.turns)
    return {"runs": [run(store, turns, s, args.budget) for s in SETUPS]}


def _show(table: AddressTable, address: str) -> dict[str, Any]:
    vaddr = parse(address)
    page = table.get(vaddr) if vaddr is not None else None
    if page is None:
        raise ValueError(f"no page {address} (run: c5t-paging addresses --sync)")
    return {
        "page": page.label,
        "id": page.item_id,
        "file": page.file,
        "at": page.page,
        "sha": page.sha,
        "tokens": page.tokens,
        "text": table.text(page.vaddr),
    }


def _session(args: argparse.Namespace, store: MemoryStore, table: AddressTable) -> dict:
    cache = L1Cache(args.budget, make(args.policy, not args.no_tune))
    model = Tev(args.tev, args.tev_model) if args.tev else StandIn()
    pager = Pager(store, cache, model=model, prefetch=args.prefetch)
    table.sync()
    _pin(cache, table, args.pin)
    lines = [json.loads(x) for x in Path(args.turns).read_text("utf-8").splitlines() if x.strip()]
    log = Path(args.log) if args.log else None
    turns = [_turn(pager, table, line, log) for line in lines]
    out: dict[str, Any] = {"turns": turns, "stats": cache.stats.to_dict()}
    if isinstance(cache.policy, Heat):
        out["weights"] = vars(cache.policy.tuner.weights)
    if args.render:
        out["l1"] = pager.render()
    return out


def _one_turn(args: argparse.Namespace, store: MemoryStore, table: AddressTable) -> dict:
    model = Tev(args.tev, args.tev_model) if args.tev else StandIn()
    where = Path(args.state)
    kept = state.read(where)
    if kept:
        pager = state.load(store, kept, model)
    else:
        pager = Pager(store, L1Cache(args.budget, make("heat")), model=model)
    line = {"q": args.text, "need": list(filter(None, args.need.split(",")))}
    entry = _turn(pager, table, line, None)
    if args.render:
        Path(args.render).write_text(pager.render(args.layout), "utf-8")
        entry["l1_file"] = args.render
    entry["l1_pages"] = [label(v) for v in sorted(pager.cache.resident)]
    entry["stats"] = pager.cache.stats.to_dict()
    state.write(where, pager)
    return entry


def _pin(cache: L1Cache, table: AddressTable, addresses: str) -> None:
    for address in filter(None, addresses.split(",")):
        vaddr = parse(address)
        page = table.get(vaddr) if vaddr is not None else None
        if page is None:
            raise ValueError(f"no page {address} to pin")
        cache.pin(page.vaddr, page.tokens, 0)


def _turn(pager: Pager, table: AddressTable, line: dict, log: Path | None) -> dict[str, Any]:
    routed = pager.start(line["q"])
    hits = {}
    for want in line.get("need", []):
        vaddr = parse(want)
        page = table.get(vaddr) if vaddr is not None else table.of(want)
        if page:
            hits[label(page.vaddr)] = pager.need(page.vaddr)
    entry = pager.end(line["q"]) | {"route": routed, "hits": hits}
    if log:
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry
