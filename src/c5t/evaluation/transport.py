"""Ask the read-only Codex bridge to record and verify one fresh conversation turn."""

import json
import shutil
import subprocess
from pathlib import Path


def live(machines, stage, text):
    root = machines.root
    work = root / ("empty-" + stage)
    work.mkdir()
    git = shutil.which("git")
    if not git:
        raise RuntimeError("git missing")
    subprocess.run([git, "init", "-q", str(work)], check=True, timeout=machines.remaining())  # noqa: S603
    prompt = root / (stage + ".txt")
    prompt.write_text(text, encoding="utf-8")
    model_args = [] if machines.model == "default" else ["--model", machines.model]
    out = machines.call(
        "execution.harness",
        "run",
        "codex",
        "--mode",
        "read-only",
        "--workdir",
        work,
        "--run-dir",
        root / stage,
        *model_args,
        "--role",
        "reviewer" if stage == "review" else "author",
        "--prompt-file",
        prompt,
        "--timeout",
        max(0.1, machines.remaining() - 3),
    )
    return checked(out, machines, model_args)


def checked(out, machines, model_args):
    if (
        out["status"] != "OK"
        or not machines.call("execution.harness", "verify", out["receipt"])["ok"]
    ):
        raise RuntimeError("unsuccessful or unverifiable turn")
    rec = json.loads(Path(out["receipt"]).read_text("utf-8"))
    if set(rec["actions"]) - {"agent_message", "reasoning", "plan_update"} or rec["denied_tools"]:
        raise RuntimeError("tool use prohibited in this conversation benchmark")
    reported = rec["model"]["reported"]
    if model_args and reported and reported != machines.model:
        raise RuntimeError("unexpected model")
    return Path(out["answer_file"]).read_text("utf-8"), rec
