"""Command line for the bridges: run a task, check a tool, print a hook entry, check a receipt.

  c5t-harness run codex|agy --workdir DIR --run-dir DIR (--prompt-file F | --prompt TEXT)
                  [--mode read-only|write] [--model NAME] [--timeout S] [--exe PATH]
                  [--protect PATTERN ...] [--intent ID] [--role ROLE] [--run-id ID]
                  [--call-log FILE]   (default: RUN_DIR/calls.jsonl, shared c5t.call.v1 lines)
                  [--plan-folder RUN_FOLDER]   (write mode: the c5t run folder with the OK'd plan)
  c5t-harness check codex|agy|pi [--exe PATH] [--workdir DIR]   installed? version? signed in? hook?
  c5t-harness hook-config codex|agy|pi --shim PATH -- <c5t hook command...>   prints, writes nothing
  c5t-harness verify RECEIPT                                  self hash and file hashes
  c5t-harness plan set RUN_FOLDER --file plan.md               write the plan (drops any OK)
  c5t-harness plan ok RUN_FOLDER --by NAME                     the owner's OK (the Herdr button)
  c5t-harness plan check RUN_FOLDER --kind code|ask|brainstorm
  c5t-harness plan sign RUN_FOLDER... --by NAME --key FILE      one key touch OKs all of them
  c5t-harness key how [--name primary]                          the command that makes a key
  c5t-harness key add PUB_FILE --name primary|backup            register a hardware key
  c5t-harness key list                                          registered keys
  c5t-harness night add RUN_FOLDER --bridge codex|agy --by NAME [--model M] [--timeout S]
  c5t-harness night list RUNS_DIR                               what is queued for tonight
  c5t-harness night run RUNS_DIR --workdir DIR --hours H        run the queue, write the report

Exit codes: run 0 = OK, 1 = not OK (status in the JSON), 2 = bad arguments.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from c5t.core.call_record import ROLES
from c5t.core.run_folder import RunError, RunFolder

from . import (
    approval_account,
    approval_batch,
    approval_hello,
    approval_key,
    approval_methods,
    guard,
    nightshift,
    plan_gate,
    process,
    receipt,
    runner,
)
from .agy import AgyBridge
from .agy import command as agy_command
from .agy import hooks as agy_hooks
from .codex import CodexBridge
from .codex import command as codex_command
from .codex import hooks as codex_hooks
from .contract import Mode, Task
from .pi import hooks as pi_hooks

NAMES = ("codex", "agy")


def make_bridge(name: str, exe: str | None) -> runner.Bridge:
    if name == "codex":
        return CodexBridge(exe=exe or "codex")
    return AgyBridge(exe=exe or "agy")


def cmd_run(args: argparse.Namespace) -> int:
    prompt = args.prompt if args.prompt is not None else args.prompt_file.read_text("utf-8")
    task = Task(
        prompt=prompt,
        workdir=args.workdir.resolve(),
        run_dir=args.run_dir.resolve(),
        mode=Mode(args.mode),
        model=args.model,
        timeout_s=args.timeout,
        protected=tuple(args.protect),
        intent_id=args.intent,
        role=args.role,
        run_id=args.run_id,
        call_log=args.call_log.resolve() if args.call_log else None,
        plan_folder=args.plan_folder.resolve() if args.plan_folder else None,
    )
    result = runner.run(make_bridge(args.harness, args.exe), task)
    _print(
        {
            "status": str(result.status),
            "receipt": str(result.receipt_path),
            "answer_file": str(task.run_dir / "answer.md") if result.ok else None,
            "problems": list(result.problems),
        }
    )
    return 0 if result.ok else 1


def cmd_check(args: argparse.Namespace) -> int:
    if args.harness == "pi":
        return _check_pi(args)
    bridge = make_bridge(args.harness, args.exe)
    exe = bridge.find_exe()
    out: dict[str, Any] = {"harness": args.harness, "exe": exe}
    if exe is not None:
        env, _ = process.child_env(bridge.env_extra(_probe_task(args.workdir)))
        out["version"] = process.first_line(bridge.version_argv(exe), args.workdir, env) or None
        status_argv = (
            codex_command.login_status_argv(exe)
            if args.harness == "codex"
            else agy_command.login_status_argv(exe)
        )
        out["signed_in"] = process.exit_code(status_argv, args.workdir, env) == 0
    hook = bridge.hook_state(args.workdir)
    out["hook"] = {"status": hook.status, "where": hook.where, "warnings": list(hook.warnings)}
    _print(out)
    return 0 if exe is not None and out.get("signed_in") else 1


def _check_pi(args: argparse.Namespace) -> int:
    """Pi is driven by the gateway, not a bridge: only say whether it and its hook are there."""
    exe = args.exe or shutil.which("pi")
    hook = pi_hooks.state(args.workdir)
    _print(
        {
            "harness": "pi",
            "exe": exe,
            "hook": {"status": hook.status, "where": hook.where, "warnings": list(hook.warnings)},
        }
    )
    return 0 if exe and hook.status == "installed" else 1


def cmd_hook_config(args: argparse.Namespace) -> int:
    if not args.hook:
        print("give the c5t hook command after --", file=sys.stderr)
        return 2
    if args.harness == "codex":
        where = f"{codex_hooks.managed_file()} (no trust step) or $CODEX_HOME/hooks.json"
        text = codex_hooks.render(args.shim, args.hook)
    elif args.harness == "pi":
        print(f"// goes in: {pi_hooks.extension_file()}  (whole file; this command writes nothing)")
        print(pi_hooks.render(args.shim, args.hook))
        return 0
    else:
        where = str(agy_hooks.global_file())
        text = agy_hooks.render(args.shim, args.hook)
    print(f"# goes in: {where}  (merge by hand; this command writes nothing)")
    print(text)
    return 0


def cmd_sign(args: argparse.Namespace) -> int:
    keys = approval_key.keys_file()
    try:
        runs = [RunFolder.open(f.parent, f.name) for f in args.run_folder]
        signer = approval_methods.signer(args.method, args.key)
        out = approval_batch.approve(runs, args.by, signer, keys.parent / "batches")
    except (RunError, OSError, approval_key.ApprovalError) as exc:
        _print({"ok": False, "problems": [str(exc)]})
        return 1
    _print(out)
    return 0


def _how(method: str, name: str) -> dict[str, Any]:
    if method == "windows-hello":
        return {"method": method, "run": ["c5t-harness", "key", "add-hello", "--name", name]}
    if method == "account":
        return {"method": method, "run_as_admin": approval_account.setup_commands()}
    return {"method": method, "run": approval_key.make_key_command(name), "then": "key add"}


def _key_list(keys: Path) -> dict[str, Any]:
    hello = approval_hello.read_hello_keys(approval_hello.keys_path(keys))
    rows = [{"name": k.name, "type": k.kind} for k in approval_key.read_keys(keys)]
    rows += [{"name": name, "type": "windows-hello"} for name in hello]
    return {"method": approval_methods.chosen(), "keys": rows}


def cmd_key(args: argparse.Namespace) -> int:
    keys = approval_key.keys_file()
    try:
        if args.action == "how":
            out: Any = _how(approval_methods.chosen(args.method), args.name)
        elif args.action == "add":
            account = args.account and args.name == "account"
            key = approval_key.register(args.pub, args.name, keys, allow_software=account)
            out = {"ok": True, "name": key.name, "type": key.kind, "file": str(keys)}
        elif args.action == "add-hello":
            hello = approval_hello.keys_path(keys)
            out = {"ok": True, "name": approval_hello.create(args.name, hello), "file": str(hello)}
        else:
            out = _key_list(keys)
    except (OSError, approval_key.ApprovalError) as exc:
        _print({"ok": False, "problems": [str(exc)]})
        return 1
    _print(out)
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    try:
        run = RunFolder.open(args.run_folder.parent, args.run_folder.name)
        if args.action == "set":
            out: dict[str, Any] = {
                "plan_sha256": plan_gate.set_plan(run, args.file.read_text("utf-8"))
            }
        elif args.action == "ok":
            out = plan_gate.approve(run, args.by)
        else:
            ok, why = plan_gate.check(run, args.kind)
            out = {"ok": ok, "reason": why}
    except (RunError, OSError) as exc:
        _print({"ok": False, "problems": [str(exc)]})
        return 1
    _print(out)
    return 0 if out.get("ok", True) else 1


def cmd_guard(args: argparse.Namespace) -> int:
    ok, why = guard.check(args.run_folder, args.memory_config, args.intent)
    _print({"ok": ok, "reason": why})
    return 0 if ok else 1


def cmd_verify(args: argparse.Namespace) -> int:
    problems = receipt.check(args.receipt)
    _print({"receipt": str(args.receipt), "ok": not problems, "problems": problems})
    return 0 if not problems else 1


def _probe_task(workdir: Path) -> Task:
    return Task(prompt="probe", workdir=workdir, run_dir=workdir)


def _print(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def cmd_night(args: argparse.Namespace) -> int:
    try:
        if args.action == "add":
            run = RunFolder.open(args.target.parent, args.target.name)
            entry = nightshift.Entry(args.bridge, args.model, args.timeout, args.by)
            _print(nightshift.add(run, entry))
            return 0
        if args.action == "list":
            items = nightshift.queue(args.target)
            _print({"queued": [{"run": r.id, **e.__dict__} for r, e in items]})
            return 0
        lines = nightshift.run_night(
            args.target, args.workdir, args.hours,
            lambda name, task: runner.run(make_bridge(name, None), task),
        )  # fmt: skip
        _print({"report": str(nightshift.report(args.target, lines)), "runs": len(lines)})
        return 0
    except (RunError, OSError) as exc:
        _print({"ok": False, "problems": [str(exc)]})
        return 1


def _night_parser(sub: Any) -> None:
    night = sub.add_parser("night").add_subparsers(dest="action", required=True)
    add = night.add_parser("add")
    add.add_argument("target", type=Path, help="run folder")
    add.add_argument("--bridge", choices=nightshift.BRIDGES, required=True)
    add.add_argument("--by", required=True)
    add.add_argument("--model")
    add.add_argument("--timeout", type=float, default=3600.0)
    night.add_parser("list").add_argument("target", type=Path, help="runs folder")
    run = night.add_parser("run")
    run.add_argument("target", type=Path, help="runs folder")
    run.add_argument("--workdir", type=Path, required=True)
    run.add_argument("--hours", type=float, default=8.0)
    for one in (add, run):
        one.set_defaults(func=cmd_night)
    night.choices["list"].set_defaults(func=cmd_night)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-harness")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("harness", choices=NAMES)
    run.add_argument("--workdir", type=Path, required=True)
    run.add_argument("--run-dir", type=Path, required=True)
    src = run.add_mutually_exclusive_group(required=True)
    src.add_argument("--prompt-file", type=Path)
    src.add_argument("--prompt")
    run.add_argument("--mode", choices=[m.value for m in Mode], default=Mode.READ_ONLY.value)
    run.add_argument("--model")
    run.add_argument("--timeout", type=float, default=1800.0)
    run.add_argument("--exe")
    run.add_argument("--protect", action="append", default=[])
    run.add_argument("--intent")
    run.add_argument("--role", choices=list(ROLES))
    run.add_argument("--run-id")
    run.add_argument("--call-log", type=Path)
    run.add_argument("--plan-folder", type=Path, help="run folder with the OK'd plan (write mode)")
    run.set_defaults(func=cmd_run)
    check = sub.add_parser("check")
    check.add_argument("harness", choices=(*NAMES, "pi"))
    check.add_argument("--exe")
    check.add_argument("--workdir", type=Path, default=Path.cwd())
    check.set_defaults(func=cmd_check)
    hook = sub.add_parser("hook-config")
    hook.add_argument("harness", choices=(*NAMES, "pi"))
    hook.add_argument("--shim", default="c5t-hook-shim")
    hook.set_defaults(func=cmd_hook_config)
    verify = sub.add_parser("verify")
    verify.add_argument("receipt", type=Path)
    verify.set_defaults(func=cmd_verify)
    plan = sub.add_parser("plan").add_subparsers(dest="action", required=True)
    for action in ("set", "ok", "check"):
        one = plan.add_parser(action)
        one.add_argument("run_folder", type=Path)
        one.set_defaults(func=cmd_plan)
        if action == "set":
            one.add_argument("--file", type=Path, required=True)
        elif action == "ok":
            one.add_argument("--by", required=True)
        else:
            one.add_argument("--kind", choices=plan_gate.KINDS, required=True)
    _sign_parser(plan)
    _guard_parser(sub)
    _key_parser(sub)
    _night_parser(sub)
    return p


def _guard_parser(sub: Any) -> None:
    gate = sub.add_parser("guard", help="gateway preflight: an OK'd plan and no memory brake")
    gate.add_argument("run_folder", type=Path)
    gate.add_argument("--memory-config", default="")
    gate.add_argument("--intent", default="")
    gate.set_defaults(func=cmd_guard)


def _sign_parser(plan: Any) -> None:
    sign = plan.add_parser("sign")
    sign.add_argument("run_folder", type=Path, nargs="+")
    sign.add_argument("--by", required=True)
    sign.add_argument("--method", choices=approval_methods.METHODS, default="")
    sign.add_argument("--key", type=Path, help="fido2 only: the key handle file")
    sign.set_defaults(func=cmd_sign)


def _key_parser(sub: Any) -> None:
    key = sub.add_parser("key").add_subparsers(dest="action", required=True)
    how = key.add_parser("how")
    how.add_argument("--name", default="hello")
    how.add_argument("--method", choices=approval_methods.METHODS, default="")
    add = key.add_parser("add")
    add.add_argument("pub", type=Path)
    add.add_argument("--name", required=True)
    add.add_argument("--account", action="store_true", help="the account key (an ordinary key)")
    hello = key.add_parser("add-hello", help="make the Windows Hello key (one Hello prompt)")
    hello.add_argument("--name", default="hello")
    key.add_parser("list")
    for one in key.choices.values():
        one.set_defaults(func=cmd_key)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    split = raw.index("--") if "--" in raw else len(raw)
    args = parser().parse_args(raw[:split])
    args.hook = raw[split + 1 :]
    return int(args.func(args))
