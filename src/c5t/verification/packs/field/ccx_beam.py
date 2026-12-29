"""field.ccx_beam: a cantilever solved in CalculiX, judged against the closed-form deflection.

CalculiX (``ccx``, GPL, run as its own program, never linked: on Pop from PATH, on Windows
inside WSL through ``wsl -e ccx``, or as ``$C5T_CCX``) solves a steel-like cantilever
meshed in 8-node bricks with incompatible modes (C3D8I, good in bending): one end fixed, a
total load P spread over the tip face with each node's share of the face area. The reference
is Timoshenko's tip deflection, d = P L^3 / (3 E I) + P L / (k G A) with k = 5/6, so the
check is PASS when the mean tip deflection is within ``tolerance`` (default 3 %) of it, and
twice the mesh in each direction moves the answer less than the tolerance (it has converged).
Input (all SI): length, width, height, E, nu, load, optional mesh [nx, ny, nz], tolerance.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from c5t.core import caps

from . import ccx_dat
from .result import CapStoppedError, CheckResult, InputError, Status, ToolMissingError

TIMEOUT_S = 600


def reference(beam: Mapping[str, float]) -> float:
    """Timoshenko tip deflection (m) of a rectangular cantilever under a tip load."""
    area = beam["width"] * beam["height"]
    inertia = beam["width"] * beam["height"] ** 3 / 12
    shear = beam["E"] / (2 * (1 + beam["nu"]))
    bend = beam["load"] * beam["length"] ** 3 / (3 * beam["E"] * inertia)
    return bend + beam["load"] * beam["length"] / (5 / 6 * shear * area)


def _nodes(mesh: tuple[int, int, int]) -> dict[tuple[int, int, int], int]:
    nx, ny, nz = mesh
    return {
        (i, j, k): 1 + i + (nx + 1) * (j + (ny + 1) * k)
        for k in range(nz + 1)
        for j in range(ny + 1)
        for i in range(nx + 1)
    }


def _weight(j: int, k: int, mesh: tuple[int, int, int]) -> float:
    """A tip node's share of the face area (corners 1/4 cell, edges 1/2, inside 1)."""
    _, ny, nz = mesh
    return (0.5 if j in (0, ny) else 1.0) * (0.5 if k in (0, nz) else 1.0) / (ny * nz)


def deck(beam: Mapping[str, float], mesh: tuple[int, int, int]) -> str:
    nx, ny, nz = mesh
    ids = _nodes(mesh)
    step = (beam["length"] / nx, beam["width"] / ny, beam["height"] / nz)
    lines = ["*NODE"] + [
        f"{n}, {i * step[0]:.9g}, {j * step[1]:.9g}, {k * step[2]:.9g}"
        for (i, j, k), n in ids.items()
    ]
    lines.append("*ELEMENT, TYPE=C3D8I, ELSET=EALL")
    e = 0
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                e += 1
                c = [ids[(i, j, k)], ids[(i + 1, j, k)], ids[(i + 1, j + 1, k)], ids[(i, j + 1, k)]]
                t = [
                    ids[(i, j, k + 1)],
                    ids[(i + 1, j, k + 1)],
                    ids[(i + 1, j + 1, k + 1)],
                    ids[(i, j + 1, k + 1)],
                ]
                lines.append(f"{e}, " + ", ".join(map(str, c + t)))
    fixed = [n for (i, _, _), n in ids.items() if i == 0]
    tip = {n: (j, k) for (i, j, k), n in ids.items() if i == nx}
    lines += _nset("FIX", fixed) + _nset("TIP", list(tip))
    lines += [
        "*MATERIAL, NAME=M",
        "*ELASTIC",
        f"{beam['E']:.9g}, {beam['nu']:.9g}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=M",
        "*STEP",
        "*STATIC",
        "*BOUNDARY",
        "FIX, 1, 3",
        "*CLOAD",
    ]
    lines += [f"{n}, 3, {-beam['load'] * _weight(j, k, mesh):.12g}" for n, (j, k) in tip.items()]
    lines += ["*NODE PRINT, NSET=TIP", "U", "*END STEP", ""]
    return "\n".join(lines)


def _nset(name: str, nodes: list[int]) -> list[str]:
    rows = [", ".join(map(str, nodes[i : i + 8])) for i in range(0, len(nodes), 8)]
    return [f"*NSET, NSET={name}", *rows]


def ccx_command() -> tuple[str, ...]:
    """How to start ccx here: $C5T_CCX, ccx on PATH (Pop, Linux), or ccx inside WSL (Windows)."""
    given = os.environ.get("C5T_CCX", "").split()
    if given:
        return tuple(given)
    exe = shutil.which("ccx") or shutil.which("ccx_2.21")
    if exe:
        return (exe,)
    wsl = shutil.which("wsl")
    if wsl:
        probe = subprocess.run(  # noqa: S603 (wsl.exe asking whether ccx exists inside)
            [wsl, "-e", "sh", "-c", "command -v ccx"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if probe.returncode == 0:
            return (wsl, "-e", "ccx")
    raise ToolMissingError("CalculiX (ccx) is not on PATH nor in WSL (c5t-services.sh install)")


def solve(beam: Mapping[str, float], mesh: tuple[int, int, int]) -> float:
    """Mean downward tip deflection (m) from ccx (wsl.exe keeps the Windows working folder)."""
    command = ccx_command()
    with tempfile.TemporaryDirectory(prefix="c5t-ccx-") as tmp:
        (Path(tmp) / "beam.inp").write_text(deck(beam, mesh), encoding="utf-8", newline="\n")
        limit = replace(caps.caps_for("ccx"), wall_s=TIMEOUT_S)
        try:
            done = caps.run("ccx", [*command, "-i", "beam"], cwd=tmp, caps=limit)
        except OSError as exc:
            raise ToolMissingError(f"ccx could not run under its caps: {exc}") from exc
        if done.cap:
            raise CapStoppedError(f"ccx {done.cap}")
        out = Path(tmp) / "beam.dat"
        if done.returncode != 0 or not out.is_file():
            raise InputError(f"ccx did not solve (exit {done.returncode}): {done.stdout[-300:]}")
        try:
            uz = ccx_dat.uz(out)
        except ValueError as exc:
            raise InputError(f"ccx printed a row that isn't a number: {exc}") from exc
    if not uz:
        raise InputError("ccx printed no tip displacements")
    return -sum(uz) / len(uz)


def _beam(data: Mapping[str, Any]) -> tuple[dict[str, float], tuple[int, int, int], float]:
    try:
        beam = {k: float(data[k]) for k in ("length", "width", "height", "E", "nu", "load")}
        mesh = tuple(int(n) for n in data.get("mesh", (16, 2, 4)))
        tol = float(data.get("tolerance", 0.03))
    except (KeyError, TypeError, ValueError) as exc:
        raise InputError(f"needs length, width, height, E, nu, load (SI): {exc}") from exc
    if len(mesh) != 3 or min(mesh) < 1 or min(beam.values()) <= 0 or beam["nu"] >= 0.5:
        raise InputError("positive sizes and load, mesh of three counts, 0 < nu < 0.5")
    return beam, mesh, tol  # type: ignore[return-value]


def ccx_beam(data: Mapping[str, Any], _base: Path) -> CheckResult:
    beam, mesh, tol = _beam(data)
    exact = reference(beam)
    coarse, fine = solve(beam, mesh), solve(beam, tuple(2 * n for n in mesh))
    error, moved = abs(fine - exact) / exact, abs(fine - coarse) / exact
    evidence: dict[str, Any] = {
        "tip_deflection_m": {"coarse": coarse, "fine": fine},
        "mesh": list(mesh),
        "element": "C3D8I",
        "solver": "CalculiX ccx",
        "error": error,
        "mesh_change": moved,
        "tolerance": tol,
    }
    if error <= tol and moved <= tol:
        evidence["reference"] = {
            "kind": "closed_form",
            "formula": "Timoshenko tip deflection",
            "value_m": exact,
        }
        return CheckResult(
            fine,
            "m",
            Status.PASS,
            evidence,
            f"tip deflection within {error:.2%} of the closed form, converged",
        )
    why = (
        f"{error:.2%} from the closed form"
        if error > tol
        else f"mesh not converged: doubling it moved the answer {moved:.2%}"
    )
    return CheckResult(fine, "m", Status.FAIL, evidence, why)
