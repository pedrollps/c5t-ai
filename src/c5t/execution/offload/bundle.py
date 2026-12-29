"""Builds what Kaggle gets (a private inputs dataset, a private offline script) and the plan."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from c5t.execution.offload.job import Job

WRAPPER = Path(__file__).with_name("wrapper.py")


def sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def plan(job: Job) -> dict:
    """What would be uploaded, with hashes; its own hash is what the owner confirms."""
    body = {
        "kernel": job.kernel,
        "dataset": job.dataset,
        "private": True,
        "internet": False,
        "accelerator": job.accelerator,
        "timeout_s": job.timeout_s,
        "script": {job.script.name: sha(job.script)},
        "inputs": {p.relative_to(job.folder).as_posix(): sha(p) for p in job.inputs},
        "bytes": sum(p.stat().st_size for p in (job.script, *job.inputs)),
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return {**body, "plan_id": digest}


def build(job: Job, out: Path) -> tuple[Path, Path]:
    data, code = out / "dataset", out / "kernel"
    for folder in (data, code):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
    for p in job.inputs:
        dest = data / p.relative_to(job.folder)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
    (data / "dataset-metadata.json").write_text(
        json.dumps(
            {"title": f"{job.slug}-inputs", "id": job.dataset, "licenses": [{"name": "other"}]},
            indent=1,
        ),
        "utf-8",
        newline="\n",
    )
    shutil.copy2(job.script, code / job.script.name)
    wrapper = WRAPPER.read_text("utf-8").replace("@SCRIPT@", job.script.name)
    (code / "run_c5t.py").write_text(wrapper, "utf-8", newline="\n")
    meta = {
        "id": job.kernel,
        "title": job.title,
        "code_file": "run_c5t.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": job.accelerator != "none",
        "enable_tpu": False,
        "enable_internet": False,
        "machine_shape": "" if job.accelerator == "none" else job.accelerator,
        "dataset_sources": [job.dataset],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    (code / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), "utf-8", newline="\n")
    return data, code
