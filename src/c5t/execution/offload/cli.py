"""Command line: `c5t-offload plan | run | fetch | verify JOB` for GPU runs on Kaggle."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c5t.execution.offload import bundle, kaggle, receipt
from c5t.execution.offload.job import JobError, load


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-offload", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan", help="show what would be uploaded, and its plan id").add_argument(
        "job", type=Path
    )
    for name, what in (
        ("run", "upload and start (needs --confirm PLAN_ID)"),
        ("fetch", "wait for the run, download, check, write the receipt"),
        ("verify", "check downloaded outputs again"),
    ):
        s = sub.add_parser(name, help=what)
        s.add_argument("job", type=Path)
        s.add_argument("--work", type=Path, required=True, help="local folder for this job")
        if name == "run":
            s.add_argument(
                "--confirm", required=True, help="the plan id from `plan`, after reading it"
            )
    return p


def _run(job_path: Path, work: Path, confirm: str) -> dict:
    job = load(job_path)
    plan = bundle.plan(job)
    if confirm != plan["plan_id"]:
        raise JobError(
            f"the plan id is {plan['plan_id']}; read `c5t-offload plan` and pass that to --confirm"
        )
    data, code = bundle.build(job, work)
    (work / "plan.json").write_text(json.dumps(plan, indent=1), "utf-8", newline="\n")
    how = kaggle.upload_inputs(job, data, f"c5t plan {plan['plan_id']}")
    kaggle.wait_ready(job)
    kaggle.push(job, code)
    return {"state": "started", "kernel": job.kernel, "dataset": how, "plan_id": plan["plan_id"]}


def _fetch(job_path: Path, work: Path, wait: bool) -> dict:
    job = load(job_path)
    plan = json.loads((work / "plan.json").read_text("utf-8"))
    state = kaggle.wait_done(job) if wait else "COMPLETE"
    out = kaggle.download(job, work / "output") if wait else work / "output"
    rec = receipt.verify(plan, out, state)
    rec["receipt"] = str(receipt.write(rec, out))
    return rec


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.cmd == "plan":
            out = bundle.plan(load(args.job))
        elif args.cmd == "run":
            out = _run(args.job, args.work, args.confirm)
        else:
            out = _fetch(args.job, args.work, wait=args.cmd == "fetch")
    except (JobError, kaggle.KaggleMissingError, OSError, ValueError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    return 0
