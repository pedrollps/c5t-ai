"""Probe parsing, the memory plan, the queue's decisions and llama-server arguments."""

import json
from pathlib import Path

import pytest

from c5t.execution.scheduler.args import server
from c5t.execution.scheduler.budget import Model, plan
from c5t.execution.scheduler.cli import main
from c5t.execution.scheduler.config import ConfigError, load
from c5t.execution.scheduler.probe import Machine, parse_meminfo, parse_smi
from c5t.execution.scheduler.queue import Job, Queue

EXAMPLE = Path(server.__code__.co_filename).with_name("sched.example.toml")


def test_probe_parsers() -> None:
    assert parse_smi("NVIDIA GeForce RTX 5060 Laptop GPU, 8151, 612") == (
        "NVIDIA GeForce RTX 5060 Laptop GPU",
        8151,
        612,
    )
    assert parse_smi("garbage") is None
    assert parse_meminfo("MemTotal: 16000000 kB\nMemAvailable: 8000000 kB\n") == (15625, 7812)


def test_kv_cache_size_follows_the_formula() -> None:
    m = Model("w", "w.gguf", 4800, layers=36, kv_heads=8, head_dim=128, ctx=8192, cache="q8_0")
    assert m.kv_mib() == round(2 * 36 * 8192 * 8 * 128 * 34 / 32 / 2**20)  # 612
    f16 = Model("w", "w.gguf", 4800, 36, 8, 128, 8192, cache="f16")
    assert f16.kv_mib() == 1152 and m.kv_mib() < f16.kv_mib()


def test_plan_fits_or_says_how_much_is_missing() -> None:
    reserve, models = load(EXAMPLE)
    pc = Machine("RTX 5060", 8151, 600, 15625, 9000, 16)
    out = plan(pc, reserve, models["resident"], models["worker"], models["embedder"])
    assert out.worker_room_mib == 8151 - 600 - models["resident"].need_mib()
    # with the example's guessed sizes, an 8k-context worker is just short; the plan says so
    # and gives the context that fits
    assert not out.fits and any("fits with a context of" in x for x in out.lines)
    roomy = Machine("RTX 5060", 8151, 300, 15625, 9000, 16)
    assert plan(roomy, 300, models["resident"], models["worker"], models["embedder"]).fits
    small = Machine("small", 6144, 600, 15625, 9000, 16)
    short = plan(small, reserve, models["resident"], models["worker"], models["embedder"])
    assert not short.fits and any("MiB short" in x for x in short.lines)
    busy = Machine("RTX 5060", 8151, 2000, 15625, 9000, 16)
    lines = plan(busy, reserve, models["resident"], models["worker"], models["embedder"]).lines
    assert "already has 2000 MiB" in lines[0]


def test_plan_refuses_to_guess_without_a_probe() -> None:
    _, m = load(EXAMPLE)
    out = plan(
        Machine(None, None, None, None, None, 4), 600, m["resident"], m["worker"], m["embedder"]
    )
    assert not out.fits and "not measured" in out.lines[0]


def test_queue_one_gpu_slot_cpu_fallback_and_waiting() -> None:
    q = Queue(worker_room_mib=5800, ram_free_mib=4000)
    assert q.submit(Job("code-a", gpu_mib=5600, ram_mib=6000, mode="gpu")) == "gpu"
    assert q.submit(Job("code-b", gpu_mib=5600, ram_mib=6000, mode="gpu")) == "wait"
    assert q.submit(Job("embed", ram_mib=800, mode="cpu")) == "cpu"
    assert q.submit(Job("summ", gpu_mib=5600, ram_mib=3000, mode="gpu_or_cpu")) == "cpu"
    assert q.submit(Job("big", gpu_mib=9000, mode="gpu", priority=5)) == "wait"
    assert q.finish("code-a") == [("code-b", "gpu")]
    assert q.log[1] == {"job": "code-b", "event": "wait", "why": "worker slot busy with code-a"}


def test_server_arguments() -> None:
    _, m = load(EXAMPLE)
    tev = server(m["resident"], "resident", 8)
    assert tev[tev.index("-ctk") + 1] == "q8_0" and tev[tev.index("-fa") + 1] == "on"
    assert "--host" in tev and tev[tev.index("--host") + 1] == "127.0.0.1"
    emb = server(m["embedder"], "embedder", 8)
    assert emb[emb.index("-ngl") + 1] == "0" and "--embedding" in emb


def test_config_errors(tmp_path) -> None:
    bad = tmp_path / "s.toml"
    bad.write_text("[gpu]\nreserve_mib = 600\n", "utf-8")
    with pytest.raises(ConfigError, match="missing"):
        load(bad)


def test_cli_args(capsys) -> None:
    assert main(["args", "--config", str(EXAMPLE)]) == 0
    assert set(json.loads(capsys.readouterr().out)) == {"resident", "worker", "embedder"}


def test_duplicate_jobs_keep_their_reservations():
    q = Queue(10, 10)
    for name, mode in (("a", "cpu"), ("b", "gpu"), ("c", "gpu")):
        q.submit(Job(name, mode=mode, ram_mib=10))
        with pytest.raises(ValueError):
            q.submit(Job(name))
    assert q.cpu_running == {"a": 10}
    assert q.gpu_busy == "b" and len(q.waiting) == 1
    for bad in ({"ram_mib": -1}, {"gpu_mib": True}, {"mode": "typo"}):
        with pytest.raises(ValueError):
            Job("new", **bad)
