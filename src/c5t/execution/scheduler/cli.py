"""c5t-sched: measure the PC, plan the local models' memory, print llama-server commands.

c5t-sched probe                          (GPU name and MiB, RAM, CPUs; nothing assumed)
c5t-sched plan --config sched.toml       (does tev1 + one worker fit; what's left of RAM)
c5t-sched args --config sched.toml       (the three llama-server command lines)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from .args import server
from .budget import plan
from .config import ROLES, ConfigError, load
from .llama import RECEIPT_WORDS, SchemaError, chat, complete
from .probe import machine

ASK = "Write the receipt words for this claim: the clutch re-engaged 0.592 s late in the trace."


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="c5t-sched", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe", help="measure GPU, RAM and CPUs")
    for name in ("plan", "args"):
        sub.add_parser(name).add_argument("--config", required=True, help="sched.toml")
    receipt = sub.add_parser("receipt", help="one schema-held call to a running llama-server")
    receipt.add_argument("--url", default="http://127.0.0.1:8080")
    receipt.add_argument("--raw", action="store_true", help="/completion instead of chat")
    args = parser.parse_args(argv)
    if args.command == "receipt":
        return _receipt(args.url, args.raw)
    found = machine()
    if args.command == "probe":
        print(json.dumps(found.to_dict(), indent=2))
        return 0
    try:
        reserve, models = load(args.config)
    except (ConfigError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    if args.command == "plan":
        out = plan(found, reserve, models["resident"], models["worker"], models["embedder"])
        print(json.dumps(out.to_dict(), indent=2))
        return 0 if out.fits else 1
    threads = max(1, found.cpus // 2)
    print(json.dumps({role: server(models[role], role, threads) for role in ROLES}, indent=2))
    return 0


def _receipt(url: str, raw: bool) -> int:
    try:
        if raw:
            answer = complete(url, ASK + "\n", schema=RECEIPT_WORDS, max_tokens=400)
        else:
            answer = chat(url, [{"role": "user", "content": ASK}], RECEIPT_WORDS, 400)
    except SchemaError as exc:
        print(json.dumps({"valid": False, "error": str(exc)}))
        return 1
    except OSError as exc:
        print(json.dumps({"error": f"no answer from {url}: {exc}"}), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "valid": True,
                "receipt_words": answer.data,
                "prompt_tokens": answer.prompt_tokens,
                "cached_tokens": answer.cached_tokens,
                "prompt_ms": answer.prompt_ms,
                "predicted_ms": answer.predicted_ms,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0
