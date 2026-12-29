"""Measure isolated development solver reuse serially under the benchmark campaign lock."""

import argparse
import hashlib
import json
import math
import secrets
import shutil
import subprocess
from pathlib import Path

from c5t.core.lock import FileLock
from c5t.verification.checkrun.journal import atomic
from c5t.verification.checkrun.sandbox import cleanup, command

TASKS = ("emps", "tanks", "silverbox")


def _prepare(task, spec, templates, folder):
    training = Path(spec["training"])
    dt = float(json.loads((training.parent / "meta.json").read_text("utf-8"))["Ts"])
    if not 0 < dt < math.inf or spec["policy"].get("dt") not in (None, dt):
        raise ValueError("sampling period mismatch")
    dest = folder / task
    dest.mkdir()
    files = [
        training / "train.csv",
        *[templates / task / f for f in ("template.mo", "spec.json", "changed.json")],
    ]
    hashes = {}
    for src in files:
        if src.is_symlink() or not src.is_file():
            raise ValueError("expected a regular training or template file")
        path = dest / src.name
        shutil.copyfile(src, path)
        hashes[src.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return dest, hashes, dt


def _measure(cfg, task, templates, folder):
    dest, hashes, dt = _prepare(task, cfg["tasks"][task], templates, folder)
    token = secrets.token_hex(16)
    args = command(dict(cfg, training=str(dest), token=token), "validator")
    if args[-1] != "c5t.verification.checkrun.training_job":
        raise ValueError("expected lab validator")
    files = ["/training/" + name for name in hashes]
    args[-1:] = ["c5t.verification.packs.model.bench_probe", *files, "--dt", str(dt)]
    try:
        proc = subprocess.run(args, check=True, timeout=3600, text=True, stdout=subprocess.PIPE)  # noqa: S603
    finally:
        cleanup(cfg["docker"], token)
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    return dict(task=task, image=cfg["validator_image"], dt=dt, sha256=hashes, measurement=result)


def measure(cfg, templates, output):
    if cfg["stage"] != "development":
        raise ValueError("development only")
    if cfg.get("source_root"):
        from c5t.verification.checkrun.pc import verify_host

        verify_host(cfg)
    root = Path(cfg["root"]).resolve()
    with FileLock(root / "campaign", timeout_s=0, stale_s=math.inf):
        folder = output.resolve()
        folder.mkdir(parents=True)
        for task in TASKS:
            row = _measure(cfg, task, templates, folder)
            atomic(folder / (task + ".json"), json.dumps(row, allow_nan=False).encode())
            print(json.dumps(row, allow_nan=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("config", "templates", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    measure(json.loads(args.config.read_text("utf-8")), args.templates, args.output)


if __name__ == "__main__":
    main()
