"""Command line.

  c5t-gateway serve        [--config PATH]          HTTP server on the configured loopback port
  c5t-gateway route TEXT   [--config PATH]          which model would take this turn (JSON)
  c5t-gateway route --review-of MODEL               which model reviews MODEL's work
  c5t-gateway run (--prompt TEXT | --prompt-file P) route and run one headless turn (JSON)
  c5t-gateway check-config [--config PATH]          load the config and print a summary
  c5t-gateway verify FILE                           check a receipt log's chain

--config defaults to the file named by C5T_GATEWAY_CONFIG.
Exit codes: 0 ok, 1 the turn or the check failed, 2 bad usage or config.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from c5t.core import call_schema

from . import config as cfgmod
from .receipts import ReceiptLog
from .router import RouterClient
from .service import Service
from .workers import CliLauncher

CONFIG_ENV = "C5T_GATEWAY_CONFIG"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-gateway", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "route", "run", "check-config"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--config", default=os.environ.get(CONFIG_ENV))
    route = sub.choices["route"]
    route.add_argument("text", nargs="?", default="")
    route.add_argument("--review-of")
    route.add_argument("--prompt-file")
    run = sub.choices["run"]
    group = run.add_mutually_exclusive_group(required=True)
    group.add_argument("--prompt")
    group.add_argument("--prompt-file")
    sub.add_parser("verify").add_argument("file")
    return parser


def _print(obj: Any) -> None:
    json.dump(obj, sys.stdout, indent=2, sort_keys=True, ensure_ascii=False)
    sys.stdout.write("\n")


def _service(config: cfgmod.Config) -> Service:
    router = RouterClient(config.router, config.models)
    return Service(config, router, ReceiptLog(config.receipts))


def _summary(config: cfgmod.Config) -> dict[str, Any]:
    preview = CliLauncher(config.adapter, config.workdir, 0).argv("{model}", "{prompt}")
    key_env = config.router.api_key_env
    return {
        "listen": f"{config.host}:{config.port}",
        "alias": config.alias,
        "router": {
            "base_url": config.router.base_url,
            "model": config.router.model,
            "key_env_set": bool(key_env and os.environ.get(key_env)),
        },
        "worker_adapter": config.adapter.name,
        "worker_command": preview,
        "worker_command_found": shutil.which(preview[0]) is not None,
        "models": list(config.model_names()),
        "default_model": config.default_model,
        "max_prompt_tokens": config.min_context(),
        "helpers": sorted(config.helpers),
        "receipts": str(config.receipts),
    }


def _serve(config: cfgmod.Config) -> int:
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(config, _service(config)), host=config.host, port=config.port)
    return 0


def _run(config: cfgmod.Config, args: argparse.Namespace) -> int:
    text = args.prompt if args.prompt is not None else Path(args.prompt_file).read_text("utf-8")
    result = _service(config).turn([{"role": "user", "content": text}])
    _print(result.to_dict())
    return 0 if result.run.ok else 1


def _route(config: cfgmod.Config, args: argparse.Namespace) -> int:
    service = _service(config)
    if args.review_of:
        decision = service.review(args.review_of)
    else:
        text = Path(args.prompt_file).read_text("utf-8") if args.prompt_file else args.text
        decision = service.route([{"role": "user", "content": text}])
    _print(decision.record())
    return 0


def _verify(path: str) -> int:
    problems = call_schema.check_file(Path(path)) if Path(path).is_file() else ["no such file"]
    _print({"file": path, "ok": not problems, "problems": problems})
    return 0 if not problems else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "verify":
        return _verify(args.file)
    if not args.config:
        print(f"c5t-gateway: give --config or set {CONFIG_ENV}", file=sys.stderr)
        return 2
    try:
        config = cfgmod.load(args.config)
    except cfgmod.ConfigError as exc:
        print(f"c5t-gateway: {exc}", file=sys.stderr)
        return 2
    handlers = {
        "serve": lambda: _serve(config),
        "run": lambda: _run(config, args),
        "route": lambda: _route(config, args),
        "check-config": lambda: _print(_summary(config)) or 0,
    }
    return handlers[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())
