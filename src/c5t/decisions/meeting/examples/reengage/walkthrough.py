"""Walks the owner's re-engage example through the plan stage chat, step by step, on practice data.

Their words (2026-12-25): find the eCVT re-engage point step by step, first in a simulation that
is shown to match reality, then in the real car. Every number here is practice data from the
packs' fixtures (SYNTHETIC or invented, labelled so in each fixture):

1. meeting: memory is asked first; checks are asked as plain questions; ideas kept as notes;
2. requirements, each with its reason: the motor model matches the measured log (data
   residual), the simulation matches a closed form (model reference), runs repeat bit for bit
   (eCVT seeds), and re-engage within 0.5 s of DRIVE (their judgment, plus the rule's source);
3. plan from the locked requirements, approved by them;
4. execution runs the re-engage workflow, the judge checks every locked requirement: the
   practice kernel comes 0.592 s late, so re-engage is not met and they step back to the
   meeting with every requirement still locked. On real car logs the same requirement is
   judged again by pointing its input at the car's trace.

    python walkthrough.py OUT_FOLDER       (prints each step and the judge's answer)
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

DECISIONS = "c5t.decisions.meeting"
PACKS = {
    "ecvt": ("c5t.verification.packs.ecvt", "fx_ecvt"),
    "data": ("c5t.verification.packs.data", "fx_data"),
}
REQUIREMENTS = {
    "R-MODEL-DATA": ("data.residual", "fx_data/input.json", "motor model vs measured log"),
    "R-SIM-REF": ("model.reference", "model-rc.json", "simulation vs closed form"),
    "R-SEEDS": ("ecvt.seeds", "fx_ecvt/inputs/seeds.json", "runs repeat bit for bit"),
    "R-REENGAGE": ("ecvt.reengage", "fx_ecvt/inputs/reengage.json", "re-engage within 0.5 s"),
}
MODEL_RC = {
    "path": "python",
    "model": "rc",
    "solver": {"t_end": 5.0},
    "output": "v_c",
    "reference": {"name": "rc_step_charge", "abs_tol": 1e-6},
}


def fixtures(module: str) -> Path:
    spec = importlib.util.find_spec(module)
    if spec is None or not spec.origin:
        raise SystemExit(f"{module} is not installed")
    here = Path(spec.origin).parent
    return here / "fixtures" if (here / "fixtures").is_dir() else here.parents[1] / "fixtures"


def prepare(root: Path) -> None:
    """Copies of the practice data and one TOML criterion per requirement, inside the root."""
    root.mkdir(parents=True, exist_ok=True)
    for module, folder in PACKS.values():
        shutil.copytree(fixtures(module) / folder, root / folder)
    (root / "model-rc.json").write_text(json.dumps(MODEL_RC), "utf-8")
    (root / "memory.toml").write_text(
        '[memory]\ndb = "mem/memory.db"\nreceipts = "mem/receipts.jsonl"\n', "utf-8"
    )
    for req, (check, data, metric) in REQUIREMENTS.items():
        text = f'metric = "{metric}"\ncheck = "{check}"\ninput = "{data}"\n'
        (root / f"{req}.toml").write_text(text, "utf-8")


def stage(root: Path, *words: str) -> dict:
    """One stage command through the decisions machine's own command line."""
    done = subprocess.run(  # noqa: S603 (our own module, argv, no shell)
        [sys.executable, "-m", DECISIONS, "--root", str(root), "stage", *words],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    out = json.loads(done.stdout if done.returncode == 0 else done.stderr)
    print(f"[{done.returncode}] stage {' '.join(words)}"[:140])
    if done.returncode != 0:
        raise SystemExit(out)
    return out


def meeting(root: Path) -> None:
    stage(
        root,
        "open",
        "RE",
        "--question",
        "Where is the re-engage point?",
        "--by",
        "owner",
        "--memory-config",
        str(root / "memory.toml"),
    )
    stage(
        root,
        "ask",
        "RE",
        "--by",
        "luna",
        "--",
        "c5t-memory",
        "--config",
        str(root / "memory.toml"),
        "lookup",
        "re-engage point",
    )  # memory first
    for req, (check, data, _) in REQUIREMENTS.items():
        stage(
            root, "ask", "RE", "--by", "luna", "--", "c5t-check", check, "--input", str(root / data)
        )
        stage(root, "note", "RE", "--by", "qwen", "--text", f"{req}: asked {check}")


def _draft_requirement(root: Path, req: str) -> None:
    stage(
        root,
        "req",
        "draft",
        "RE",
        req,
        "--by",
        "qwen",
        "--criterion-file",
        str(root / f"{req}.toml"),
    )


def requirements(root: Path) -> None:
    stage(root, "goto", "RE", "requirements", "--by", "owner")
    turns = _turns(root)
    for req, (check, _, _) in REQUIREMENTS.items():
        _draft_requirement(root, req)
        turn = next(n for n, t in turns.items() if t.get("argv", [""])[1:2] == [check])
        if req == "R-REENGAGE":
            stage(
                root,
                "req",
                "why",
                "RE",
                req,
                "--by",
                "owner",
                "--kind",
                "judgment",
                "--text",
                "The team's rule: ENGAGED within 0.5 s of DRIVE.",
            )
            stage(
                root,
                "req",
                "why",
                "RE",
                req,
                "--by",
                "qwen",
                "--kind",
                "source",
                "--text",
                "criteria/reengage.toml in the eCVT practice data",
            )
        else:
            stage(
                root,
                "req",
                "why",
                "RE",
                req,
                "--by",
                "luna",
                "--kind",
                "check",
                "--turn",
                str(turn),
            )
        stage(root, "req", "lock", "RE", req, "--by", "owner")


def _turns(root: Path) -> dict[int, dict]:
    lines = (root / "stages/RE/turns.jsonl").read_text("utf-8").splitlines()
    return {row["n"]: row for row in map(json.loads, lines)}


def walk(root: Path) -> dict:
    prepare(root)
    meeting(root)
    requirements(root)
    stage(root, "make-plan", "RE", "--by", "owner")
    stage(root, "approve-plan", "RE", "--by", "owner")
    stage(
        root,
        "execute",
        "RE",
        "--by",
        "owner",
        "--",
        "c5t-flows",
        "start",
        "ecvt-reengage",
        "--run",
        str(root / "flow-run"),
        "--path",
        f"ecvt={root / 'fx_ecvt'}",
    )
    verdict = stage(root, "judge", "RE", "--by", "owner")
    if not verdict["met"]:
        stage(root, "goto", "RE", "meeting", "--by", "owner")  # rework the algorithm
    print(json.dumps(verdict, indent=1))
    return verdict


if __name__ == "__main__":
    walk(Path(sys.argv[1]))
