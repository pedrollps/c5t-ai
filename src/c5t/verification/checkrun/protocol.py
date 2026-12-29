"""Bind all arms and repeats to the same public inputs, executable policy and offline grader."""

import hashlib
import json
from pathlib import Path

from c5t.verification.checkrun.journal import atomic


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def training_files(stage, task=None, spec=None):
    if stage == "blind" and task == "ced":
        return ("train.csv", "train_u.txt", "high.csv", "high_u.txt")
    if stage == "frochte":
        files = tuple((spec or {}).get("fit_files", ()))
        for name in files:
            if (
                Path(name).name != name
                or not name.endswith(".csv")
                or any(x in name.lower() for x in ("valid", "test", "holdout", "grade"))
            ):
                raise ValueError("only reviewed public fit CSVs allowed")
        return ("spec.md", *files)
    return ("train.csv", "train_u.txt")


def bind_protocol(cfg, task, root):
    spec = cfg["tasks"][task]
    policy = {
        k: cfg[k] for k in ("stage", "agent_image", "validator_image", "model", "agent_network")
    }
    if cfg.get("source_root"):
        from c5t.verification.checkrun.pc import verify_host

        verify_host(cfg)
        policy["source_hash"] = cfg["source_hash"]
        policy["omlib"] = cfg["omlib"]
    files = training_files(cfg["stage"], task, spec)
    policy.update(
        policy=spec["policy"],
        prompt=fingerprint(spec["prompt"]),
        inputs={n: fingerprint(Path(spec["training"]) / n) for n in files},
        grader=spec["grader_sha256"],
        tests=spec.get("tests"),
        unit=spec.get("unit"),
        freeze=cfg.get("freeze_sha256"),
        license_review=spec.get("license_review"),
    )
    if cfg["stage"] == "development" and "simrun" in spec:
        policy["simrun"] = fingerprint(spec["simrun"])
    record = root / cfg["stage"] / f"{task}.protocol.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(policy, allow_nan=False, sort_keys=True).encode()
    if record.exists():
        if record.read_bytes() != encoded:
            raise ValueError("experiment inputs changed across arms")
    else:
        atomic(record, encoded)
    return policy


def verify_release(cfg):
    """Require an independently pinned release manifest for any post-development job."""
    manifest = Path(cfg["manifest"])
    if fingerprint(manifest) != cfg["manifest_sha256"]:
        raise ValueError("release manifest changed")
    data = json.loads(manifest.read_text("utf-8"))
    if cfg["stage"] != "development":
        from c5t.verification.checkrun.release import check_archive, commitment

        check_archive(cfg)
        if data.get("campaign") != commitment(cfg):
            raise ValueError("campaign settings changed")
    for key in ("freeze_sha256", "agent_image", "validator_image", "model"):
        if cfg[key] != data[key]:
            raise ValueError(f"release mismatch: {key}")
    actual = {p.name: fingerprint(p) for p in Path(__file__).parent.glob("*.py")}
    if actual != data["launcher"]:
        raise ValueError("launcher differs from frozen release")


def create_manifest(cfg):
    """Pin a reviewed release once. Keep the returned commitment outside the mutable job root."""
    if fingerprint(cfg["freeze"]) != cfg["freeze_sha256"]:
        raise ValueError("wrong release archive")
    data = {k: cfg[k] for k in ("freeze_sha256", "agent_image", "validator_image", "model")}
    data["launcher"] = {p.name: fingerprint(p) for p in Path(__file__).parent.glob("*.py")}
    if cfg["stage"] != "development":
        from c5t.verification.checkrun.release import check_archive, commitment

        check_archive(cfg)
        data["campaign"] = commitment(cfg)
    path = Path(cfg["manifest"])
    with path.open("x", encoding="utf-8") as handle:
        json.dump(data, handle, sort_keys=True)
    return fingerprint(path)
