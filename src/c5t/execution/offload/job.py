"""Reads a job file (job.toml): what runs on Kaggle, with which inputs, and refuses unsafe ones."""

from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{4,48}[a-z0-9]$")
OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,48}$")
SECRETS = (
    "*.env",
    ".env*",
    "*.pem",
    "*.key",
    "id_rsa*",
    "id_ed25519*",
    "*token*",
    "*secret*",
    "*password*",
    "kaggle.json",
    "credentials*",
    "*.p12",
    "*.pfx",
)
ACCELERATORS = ("NvidiaTeslaT4", "NvidiaL4", "NvidiaTeslaP100", "none")
MAX_BYTES = 2 * 1024**3


class JobError(ValueError):
    """A job that can't be sent as written."""


@dataclass(frozen=True)
class Job:
    owner: str
    slug: str
    title: str
    script: Path
    inputs: tuple[Path, ...]
    accelerator: str
    timeout_s: int
    outputs: tuple[str, ...]
    folder: Path

    @property
    def kernel(self) -> str:
        return f"{self.owner}/{self.slug}"

    @property
    def dataset(self) -> str:
        return f"{self.owner}/{self.slug}-inputs"


def _secret(path: Path) -> bool:
    name = path.name.lower()
    return any(fnmatch.fnmatch(name, pat) for pat in SECRETS)


def _inputs(folder: Path, names: list[str]) -> tuple[Path, ...]:
    files = []
    for name in names:
        p = (folder / name).resolve()
        if not p.is_relative_to(folder.resolve()) or not p.is_file():
            raise JobError(f"input {name} must be a file inside the job folder")
        if _secret(p):
            raise JobError(f"input {name} looks like a key or password file; it is never uploaded")
        files.append(p)
    if sum(p.stat().st_size for p in files) > MAX_BYTES:
        raise JobError("inputs are over 2 GB")
    return tuple(files)


def _names(d: dict) -> tuple[str, str]:
    owner, slug = str(d.get("owner", "")), str(d.get("slug", ""))
    if not OWNER.match(owner) or not SLUG.match(slug):
        raise JobError(
            "owner must be a Kaggle user name; slug 6-50 lowercase letters, digits or dashes"
        )
    if d.get("public") or d.get("internet"):
        raise JobError(
            "jobs stay private and offline; public or internet runs are not allowed here"
        )
    return owner, slug


def _settings(d: dict, folder: Path) -> tuple[Path, str, int]:
    acc = str(d.get("accelerator", "NvidiaTeslaT4"))
    if acc not in ACCELERATORS:
        raise JobError(f"accelerator must be one of {', '.join(ACCELERATORS)}")
    script = (folder / str(d.get("script", ""))).resolve()
    if not script.is_relative_to(folder) or script.suffix != ".py" or not script.is_file():
        raise JobError("script must be a .py file inside the job folder")
    timeout = int(d.get("timeout_s", 3600))
    if not 60 <= timeout <= 12 * 3600:
        raise JobError("timeout_s must be between 60 and 43200")
    return script, acc, timeout


def load(path: Path) -> Job:
    try:
        d = tomllib.loads(path.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise JobError(f"can't read {path}: {exc}") from exc
    folder = path.resolve().parent
    owner, slug = _names(d)
    script, acc, timeout = _settings(d, folder)
    inputs = _inputs(folder, list(d.get("inputs", [])))
    outputs = tuple(str(o) for o in d.get("outputs", ["*"]))
    return Job(
        owner, slug, str(d.get("title", slug))[:50], script, inputs, acc, timeout, outputs, folder
    )
