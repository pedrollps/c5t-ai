"""Stand-in for the kaggle command in tests: keeps datasets, runs scripts locally, answers alike."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

STORE = Path(os.environ["FAKE_KAGGLE_STORE"])
args = sys.argv[1:]


def flag(name):
    return args[args.index(name) + 1]


def meta(folder, name):
    return json.loads((Path(folder) / name).read_text("utf-8"))


if args[:2] == ["datasets", "status"]:
    ok = (STORE / "datasets" / args[2].replace("/", "__")).is_dir()
    print("ready" if ok else "404 not found")
    sys.exit(0 if ok else 1)
if args[0] == "datasets" and args[1] in ("create", "version"):
    folder = flag("-p")
    dest = STORE / "datasets" / meta(folder, "dataset-metadata.json")["id"].replace("/", "__")
    if args[1] == "create" and dest.exists():
        sys.exit("dataset already exists")
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(folder, dest)
    sys.exit(0)
if args[:2] == ["kernels", "push"]:
    folder = Path(flag("-p"))
    m = meta(folder, "kernel-metadata.json")
    assert m["is_private"] is True and m["enable_internet"] is False
    run = STORE / "runs" / m["id"].replace("/", "__")
    shutil.rmtree(run, ignore_errors=True)
    for ds in m["dataset_sources"]:
        shutil.copytree(
            STORE / "datasets" / ds.replace("/", "__"), run / "input" / ds.split("/")[1]
        )
    shutil.copytree(folder, run / "code")
    (run / "working").mkdir(parents=True)
    done = subprocess.run(
        [sys.executable, str(run / "code" / m["code_file"])],
        cwd=run / "working",
        env={**os.environ, "C5T_KAGGLE_ROOT": str(run)},
        check=False,
    )
    (run / "status").write_text("COMPLETE" if done.returncode == 0 else "ERROR")
    print("Kernel version 1 successfully pushed.")
    sys.exit(0)
if args[:2] == ["kernels", "status"]:
    run = STORE / "runs" / args[2].replace("/", "__")
    print(f'{args[2]} has status "KernelWorkerStatus.{(run / "status").read_text("utf-8")}"')
    sys.exit(0)
if args[:2] == ["kernels", "output"]:
    run = STORE / "runs" / args[2].replace("/", "__")
    shutil.copytree(run / "working", flag("-p"), dirs_exist_ok=True)
    sys.exit(0)
sys.exit(f"stand-in does not know: {args}")
