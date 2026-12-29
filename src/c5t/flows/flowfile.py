"""Reads one fixed workflow (flow.toml): its steps, parameters and paths, checked before any run."""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MACHINES = {"search", "verification", "decision", "memory", "execution", "visuals", "setup"}
KINDS = {"command", "copy", "human"}
FLOWS = Path(__file__).resolve().parent / "definitions"


class FlowError(ValueError):
    """A flow file that can't be run as written."""


@dataclass(frozen=True)
class Step:
    id: str
    kind: str
    machine: str
    about: str
    run: tuple[str, ...] = ()
    stdin: str = ""
    cwd: str = ""
    source: str = ""
    dest: str = ""
    ask: str = ""
    choices: tuple[str, ...] = ()
    go_on: tuple[str, ...] = ("PASS", "OK")
    needs_module: str = ""
    timeout_s: float = 600.0


@dataclass(frozen=True)
class Flow:
    name: str
    about: str
    folder: Path
    steps: tuple[Step, ...]
    params: dict[str, str] = field(default_factory=dict)
    paths: dict[str, str] = field(default_factory=dict)

    def step(self, step_id: str) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise FlowError(f"no step {step_id!r} in flow {self.name}")


def names() -> list[str]:
    return sorted(p.parent.name for p in FLOWS.glob("*/flow.toml"))


def folder_sha256(folder: Path) -> str:
    """One hash over every file of the flow, so a changed flow can't resume an old run."""
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(f.relative_to(folder).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return "sha256:" + h.hexdigest()


def load(name_or_path: str) -> Flow:
    path = Path(name_or_path)
    folder = path if path.is_dir() else FLOWS / name_or_path
    file = folder / "flow.toml"
    if not file.is_file():
        raise FlowError(f"no flow {name_or_path!r}; known: {', '.join(names())}")
    data = tomllib.loads(file.read_text("utf-8"))
    steps = tuple(_step(raw) for raw in data.get("step", []))
    ids = [s.id for s in steps]
    if not steps or len(set(ids)) != len(ids):
        raise FlowError(f"{file}: steps missing or step ids repeated")
    return Flow(
        str(data.get("name", folder.name)),
        str(data.get("about", "")),
        folder,
        steps,
        {k: str(v) for k, v in data.get("params", {}).items()},
        {k: str(v) for k, v in data.get("paths", {}).items()},
    )


def _check(raw: dict) -> str:
    kind = raw.get("kind", "command")
    if kind not in KINDS or raw.get("machine", "") not in MACHINES or not raw.get("id"):
        raise FlowError(
            f"step {raw.get('id')!r}: needs an id, kind in {KINDS}, machine in {MACHINES}"
        )
    need = {"command": ("run",), "copy": ("source", "dest"), "human": ("ask",)}[kind]
    if any(not raw.get(k) for k in need):
        raise FlowError(f"step {raw['id']!r}: a {kind} step needs {', '.join(need)}")
    return kind


def _step(raw: dict) -> Step:
    kind = _check(raw)
    lists = {k: tuple(str(x) for x in raw[k]) for k in ("run", "choices", "go_on") if k in raw}
    plain = {k: raw[k] for k in Step.__dataclass_fields__ if k in raw and k not in lists}
    return Step(**{**plain, **lists, "kind": kind, "about": str(raw.get("about", ""))})
