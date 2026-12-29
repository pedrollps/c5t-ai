"""Verify frozen runtime bytes and bind reviewed campaign settings before any private use."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from c5t.verification.checkrun import blind
from c5t.verification.checkrun.pc import source_hash, verify_host
from c5t.verification.checkrun.protocol import create_manifest, fingerprint, training_files
from c5t.verification.checkrun.sandbox import source_paths
from c5t.verification.checkrun.supplier_grade import TASK_IDS


def check_archive(cfg):
    root = Path(cfg["source_root"]).resolve()
    if root != Path(__file__).resolve().parents[4] or source_hash(cfg) != cfg["source_hash"]:
        raise ValueError("different staging source")
    if fingerprint(cfg["freeze"]) != cfg["freeze_sha256"]:
        raise ValueError("release bytes changed")
    with zipfile.ZipFile(cfg["freeze"]) as z:
        actual = _actual(cfg, root)
        expected = _expected(cfg, z)
        if not expected or set(actual) != expected:
            raise ValueError("runtime file set differs from archive")
        for name, path in actual.items():
            if path.read_bytes() != z.read(name):
                raise ValueError("modified file " + name)


def commitment(cfg):
    data = {k: v for k, v in cfg.items() if k != "manifest_sha256"}
    inputs = {}
    for task, spec in cfg["tasks"].items():
        files = [Path(spec["training"]) / name for name in training_files(cfg["stage"], task, spec)]
        files.extend([Path(spec["grader"]), Path(spec["prompt"])])
        inputs[task] = [fingerprint(p) for p in files]
    return hashlib.sha256(json.dumps([data, inputs], allow_nan=False).encode()).hexdigest()


def _lab(task, spec, dest):
    meta = blind.prepare(task, dest, spec["license_review"])
    policy = spec["policy"]
    policy.update(
        dt=meta["dt"], n_init=meta.pop("n_init"), unit="V" if task != "ced" else "ticks/s"
    )
    grader = Path(__file__).with_name("blind_grade.py")
    return dict(
        meta,
        policy=policy,
        prompt=spec["prompt"],
        grader=str(grader),
        grader_sha256=fingerprint(grader),
    )


def _supplier(task, spec):
    if fingerprint(spec["grader"]) != spec["grader_sha256"] or not spec["arguments"]:
        raise ValueError("missing verified grader command")
    if spec.get("reviewed_public_files") is not True:
        raise ValueError("review handover files before running")
    names = training_files("frochte", task, spec)
    cases = spec["policy"]["experiments"]
    if not cases or any(case["file"] not in names[1:] for case in cases):
        raise ValueError("missing public training experiment")
    return spec


def validate_plan(stage, tasks):
    if stage not in ("frochte", "blind"):
        raise ValueError("unknown phase")
    if set(tasks) != set(blind.FORMATS if stage == "blind" else TASK_IDS):
        raise ValueError("incomplete phase")
    for task, spec in tasks.items():
        Path(spec["prompt"]).resolve(strict=True)
        if stage == "blind":
            blind.authorize(task, spec["license_review"])
            for name in ("scale", "tol", "lam", "budget"):
                if not 0 < spec["policy"][name] < float("inf"):
                    raise ValueError("predeclare fit policy")
        else:
            _supplier(task, spec)


def prepare(base, plan, archive, digest, dest):
    if plan.get("development_accepted") is not True:
        raise ValueError("await development signoff")
    stage = plan["stage"]
    tasks = plan["tasks"]
    validate_plan(stage, tasks)
    cfg = dict(
        base,
        stage=stage,
        freeze=str(archive.resolve()),
        freeze_sha256=digest,
        manifest=str((dest / "manifest.json").resolve()),
        tasks={},
    )
    check_archive(cfg)
    verify_host(cfg)
    for spec in tasks.values():
        spec["prompt"] = str(Path(spec["prompt"]).resolve(strict=True))
        if stage == "frochte":
            for key in ("grader", "training"):
                spec[key] = str(Path(spec[key]).resolve(strict=True))
    dest.mkdir(parents=True, mode=0o700)
    for task, spec in tasks.items():
        cfg["tasks"][task] = _lab(task, spec, dest / task) if stage == "blind" else spec
    cfg["manifest_sha256"] = create_manifest(cfg)
    (dest / "campaign.json").write_text(json.dumps(cfg, allow_nan=False, indent=2))
    print(cfg["manifest_sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "plan", "archive", "destination"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    prepare(
        json.loads(args.base.read_text()),
        json.loads(args.plan.read_text()),
        args.archive,
        args.sha256,
        args.destination,
    )


def _actual(cfg, root):
    paths = {
        p
        for _, folder in source_paths(cfg)
        for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    actual = {p.relative_to(root).as_posix(): p for p in paths}
    return actual


def _expected(cfg, z):
    prefixes = tuple(f"{pack}/" for pack, _ in source_paths(cfg))
    expected = {n for n in z.namelist() if n.startswith(prefixes) and not n.endswith("/")}
    return expected


if __name__ == "__main__":
    main()
