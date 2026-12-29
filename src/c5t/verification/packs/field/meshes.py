"""Builds the triangle meshes for each case at a given level, with the named boundary nodes.

Level n means n divisions along the direction the answer changes (x for the slab, r for the
coax, r inside and outside the wire). Boundary nodes are picked by position, since chord
midpoints on a circle sit inside it. The third item is the elements that carry the source
(None = all of them).
"""

from __future__ import annotations

from typing import Any

from .case_file import Case
from .coax import Coax
from .result import ToolMissingError
from .slab import Slab
from .wire import Wire


def _skfem() -> Any:
    try:
        import skfem
    except ImportError as exc:
        raise ToolMissingError("scikit-fem is not installed") from exc
    return skfem


def _np() -> Any:
    try:
        import numpy
    except ImportError as exc:
        raise ToolMissingError("numpy is not installed") from exc
    return numpy


def slab_mesh(slab: Slab, level: int) -> tuple[Any, dict[str, Any]]:
    np, skfem = _np(), _skfem()
    xs = np.linspace(0.0, slab.length, level + 1)
    ys = np.linspace(0.0, slab.height, max(2, level // 4) + 1)
    mesh = skfem.MeshTri.init_tensor(xs, ys)
    x = mesh.p[0]
    tol = 1e-12 * slab.length
    return mesh, {
        "left": np.flatnonzero(np.abs(x) <= tol),
        "right": np.flatnonzero(np.abs(x - slab.length) <= tol),
    }


def annulus_mesh(coax: Coax, level: int) -> tuple[Any, dict[str, Any]]:
    np, skfem = _np(), _skfem()
    radii = coax.r_inner * (coax.r_outer / coax.r_inner) ** (np.arange(level + 1) / level)
    points, tris = _rings(np, False, radii, 8 * level)
    mesh = skfem.MeshTri(np.ascontiguousarray(points), np.ascontiguousarray(tris))
    radius = np.hypot(*mesh.p)
    return mesh, {
        "inner": np.flatnonzero(np.isclose(radius, coax.r_inner, rtol=1e-9)),
        "outer": np.flatnonzero(np.isclose(radius, coax.r_outer, rtol=1e-9)),
    }


def _rings(np: Any, center: bool, radii: Any, turns: int) -> tuple[Any, Any]:
    """Points on rings of `radii` (and the center), triangles between rings and a center fan."""
    angles = np.arange(turns) * 2 * np.pi / turns
    r, a = np.meshgrid(radii, angles, indexing="ij")
    ring_pts = np.vstack([(r * np.cos(a)).ravel(), (r * np.sin(a)).ravel()])
    first = 1 if center else 0
    i, j = np.meshgrid(np.arange(len(radii) - 1), np.arange(turns), indexing="ij")
    p00, p10 = first + i * turns + j, first + (i + 1) * turns + j
    p11, p01 = first + (i + 1) * turns + (j + 1) % turns, first + i * turns + (j + 1) % turns
    tris = [
        np.vstack([p00.ravel(), p10.ravel(), p11.ravel()]),
        np.vstack([p00.ravel(), p11.ravel(), p01.ravel()]),
    ]
    if center:
        ring = np.arange(turns)
        tris.insert(0, np.vstack([np.zeros(turns, dtype=int), 1 + ring, 1 + (ring + 1) % turns]))
        ring_pts = np.hstack([np.zeros((2, 1)), ring_pts])
    return ring_pts, np.hstack(tris)


def disk_mesh(wire: Wire, level: int) -> tuple[Any, dict[str, Any], Any]:
    """Center fan, `level` rings inside the wire (a ring sits exactly on its edge), `level`
    rings outside, spaced geometrically out to the boundary."""
    np, skfem = _np(), _skfem()
    turns = 8 * level
    inside = wire.r_wire * np.arange(1, level + 1) / level
    outside = wire.r_wire * (wire.r_outer / wire.r_wire) ** (np.arange(1, level + 1) / level)
    points, tris = _rings(np, True, np.concatenate([inside, outside]), turns)
    mesh = skfem.MeshTri(np.ascontiguousarray(points), np.ascontiguousarray(tris))
    centroid = np.hypot(*mesh.p[:, mesh.t].mean(axis=1))
    source = np.flatnonzero(centroid < wire.r_wire)
    outer = np.flatnonzero(np.isclose(np.hypot(*mesh.p), wire.r_outer, rtol=1e-9))
    return mesh, {"outer": outer}, source


def build(case: Case, level: int) -> tuple[Any, dict[str, Any], Any]:
    """Mesh, boundary node sets and source elements (None = all) for this case at this level."""
    if isinstance(case, Slab):
        return (*slab_mesh(case, level), None)
    if isinstance(case, Coax):
        return (*annulus_mesh(case, level), None)
    return disk_mesh(case, level)
