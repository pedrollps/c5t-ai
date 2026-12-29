"""Prepare one development campaign from local images, archived scripts and training metadata."""

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from c5t.verification.checkrun.launch import LOCKED, verify
from c5t.verification.checkrun.sandbox import command, source_paths

SIMRUN = "dac5025dd0dbb30115d3fd63c0557319c2bc588d060c2226a9ff8ce4fe10bfca"


def _local(*argv):
    return subprocess.run(  # noqa: S603 (local Docker argv without a shell)
        list(argv), check=True, text=True, stdout=subprocess.PIPE, timeout=60
    ).stdout.strip()


def _image(docker, name):
    return _local(docker, "image", "inspect", "--format", "{{.Id}}", name)


def configure(task, spec, checkpoint, lam, budget):
    train = Path(spec["training"])
    dt = float(json.loads((train.parent / "meta.json").read_text())["Ts"])
    if not (0 < dt < math.inf and 0 < lam < math.inf and budget >= 2):
        raise ValueError("invalid sampling or fit settings")
    for name in ("train.csv", "train_u.txt"):
        path = train / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"missing regular training input {path}")
    verify(spec["grader"], spec["grader_sha256"])
    verify(spec["simrun"], SIMRUN)
    spec["prompt"] = str((checkpoint / (task + ".md")).resolve(strict=True))
    spec["policy"].update(dt=dt, scale=LOCKED[task][2], lam=lam, budget=budget)


def _smoke(cfg):
    with TemporaryDirectory() as tmp:
        probe = dict(cfg, training=tmp, token=os.urandom(16).hex())
        validator = command(probe, "validator")
        script = """import shutil
from OMPython import ModelicaSystemOMC
from c5t.verification.checkrun import training_job
from c5t.verification.packs.model import bench_probe
if not shutil.which('omc'): raise RuntimeError('omc missing')
print(training_job.__file__)
"""
        path = _local(*validator[:-2], "-c", script)
        if not path.endswith("/opt/c5t/src/c5t/verification/checkrun/training_job.py"):
            raise ValueError("wrong validator source: " + path)
        agent = command(probe, "agent")
        # No API key, model invocation or external network in the version check.
        prefix = agent[: agent.index("--network")]
        print(_local(*prefix, "--network=none", cfg["agent_image"], "claude", "--version"))


def verify_host(cfg):
    if source_hash(cfg) != cfg["source_hash"]:
        raise ValueError("development source changed or wrong campaign stage")
    if _image(cfg["docker"], "c5t-om") != cfg["validator_image"]:
        raise ValueError("grader image changed")
    if cfg["stage"] == "development":
        for task in cfg["tasks"].values():
            verify(task["simrun"], SIMRUN)


def prepare(args):
    root = Path(__file__).resolve().parents[4]
    checkpoint = root / "benchmarks" / "physical" / "identification"
    cfg = json.loads((checkpoint / "development.example.json").read_text())
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Docker missing on the benchmark host")
    cfg.update(
        docker=docker,
        model=args.model,
        agent_network=args.network,
        root=str(args.root.resolve()),
        agent_image=_image(docker, args.agent),
        validator_image=_image(docker, "c5t-om"),
        source_root=str(root),
        omlib="/home/user/rb/omlib",
    )
    if not Path(cfg["omlib"]).is_dir():
        raise ValueError("missing local Modelica library directory")
    _local(docker, "network", "inspect", "--format", "{{.Name}}", args.network)
    for task, spec in cfg["tasks"].items():
        configure(task, spec, checkpoint, args.lam, args.budget)
    cfg["source_hash"] = source_hash(cfg)
    _smoke(cfg)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(cfg, out, indent=2)
    print("Configuration prepared. Run training probes before launching an agent.")


def source_hash(cfg):
    digest = hashlib.sha256()
    for pack, directory in source_paths(cfg):
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                raise ValueError("unexpected source link")
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update((pack + "/" + str(path.relative_to(directory))).encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("agent", "network", "model"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--root", type=Path, default=Path("/home/user/c5t-runs"))
    parser.add_argument("--output", type=Path, default=Path("development.json"))
    parser.add_argument("--lam", type=float, default=0.01)
    parser.add_argument("--budget", type=int, default=200)
    prepare(parser.parse_args())


if __name__ == "__main__":
    main()
