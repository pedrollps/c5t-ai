"""Run ephemeral agent or validation containers with separate access and bounded lifetimes."""

import json
import os
import re
import subprocess
from pathlib import Path
from time import monotonic


def source_paths(cfg):
    root = Path(cfg["source_root"])
    if (root / "src/c5t").is_dir():
        for part in (
            "core",
            "verification/packs/data",
            "verification/packs/model",
            "verification/checkrun",
        ):
            name = "src/c5t/" + part
            path = root / name
            if path.resolve(strict=True) != root.resolve() / name:
                raise ValueError("linked validator source")
            yield name, path
        return
    for pack in ("core", "data", "model", "checkrun"):
        yield pack, (Path(cfg["source_root"]) / pack / "src").resolve(strict=True)


def _mount_validator(cfg):
    if not cfg.get("source_root"):
        return []
    args = []
    paths = []
    for name, src in source_paths(cfg):
        dest = "/opt/c5t/" + name
        package_root = "/opt/c5t/src" if name.startswith("src/") else dest
        if package_root not in paths:
            paths.append(package_root)
        args.extend(["--mount", f"type=bind,src={src},dst={dest},readonly"])
    args.extend(["-e", "PYTHONPATH=" + ":".join(paths), "-e", "PYTHONDONTWRITEBYTECODE=1"])
    args.extend(
        [
            "--mount",
            f"type=bind,src={cfg['omlib']},dst=/omlib,readonly",
            "-e",
            "OPENMODELICALIBRARY=/omlib",
        ]
    )
    return args


def command(cfg, role):
    image = cfg[role + "_image"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("pin a local Docker image ID")
    args = [
        cfg["docker"],
        "run",
        "--pull=never",
        "--rm",
        "--entrypoint=",
        "-i",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=1000:1000",
        "--pids-limit=256",
        "--tmpfs=/tmp:rw,exec,nosuid,size=2g,mode=1777",
        "--workdir=/tmp",
        "-e",
        "HOME=/tmp",
        "--mount",
        "type=bind,src=" + cfg["training"] + ",dst=/training,readonly",
        "--label",
        "c5t.job=" + cfg["token"],
    ]
    if role == "validator":
        worker = "supplier" if cfg.get("stage") == "frochte" else "training_job"
        module = "c5t.verification.checkrun." + worker
        return [*args, *_mount_validator(cfg), "--network=none", image, "python", "-m", module]
    network = cfg["agent_network"]
    if not re.fullmatch("[a-zA-Z0-9_.-]+", network) or network in {"host", "bridge", "default"}:
        raise ValueError("use a dedicated restricted agent network")
    return [
        *args,
        "--network",
        network,
        "-e",
        "ANTHROPIC_API_KEY",
        image,
        "claude",
        "-p",
        "--model",
        cfg["model"],
        "--output-format",
        "json",
        "--allowedTools",
        "Read,Write,Edit,Bash",
    ]


def invoke(cfg, role, payload):
    timeout = float(os.environ["C5T_DEADLINE"]) - monotonic()
    if timeout <= 0:
        raise TimeoutError("run expired")
    done = subprocess.run(  # noqa: S603
        command(cfg, role),
        input=payload,
        text=True,
        stdout=subprocess.PIPE,
        timeout=timeout,
        check=True,
    )
    result = json.loads(done.stdout)
    if role == "agent":
        if result.get("is_error"):
            raise RuntimeError("the agent returned an error")
        return json.loads(result["result"])
    return result


def cleanup(docker, token):
    def call(args):
        return subprocess.run(  # noqa: S603 (operator binary, fixed cleanup arguments)
            [docker, *args],
            text=True,
            capture_output=True,
            timeout=15,
            check=True,
        ).stdout.split()

    listing = ["ps", "-aq", "--filter", "label=c5t.job=" + token]
    ids = call(listing)
    if ids:
        call(["rm", "-f", *ids])
    if call(listing):
        raise RuntimeError("sandbox still running, refusing to grade")
