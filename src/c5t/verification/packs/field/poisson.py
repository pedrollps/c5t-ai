"""Solves -div(c grad u) = s with fixed values on named nodes, using scikit-fem P1 triangles.

Returns the nodal answer, the boundary reactions (sum of K u - f on each named boundary, which is
the heat or charge crossing it) and the relative L2 error against the case's closed form.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .meshes import _np, _skfem


@dataclass(frozen=True)
class Solved:
    nodes: int
    rel_l2: float  # ||u_h - u|| / ||u|| over the mesh
    reactions: dict[str, float]
    mesh: Any


def solve(
    mesh: Any,
    sets: dict[str, Any],
    values: dict[str, float],
    material: tuple[float, float],
    exact: Any,
    source_elements: Any = None,
) -> Solved:
    """FEM answer on this mesh; `material` is (c, s), `exact(x, y)` the closed form, and the
    source acts only on `source_elements` when given (the wire's cross-section)."""
    np, skfem = _np(), _skfem()
    from skfem.helpers import dot, grad

    c, s = material
    basis = skfem.Basis(mesh, skfem.ElementTriP1())
    stiffness = skfem.asm(skfem.BilinearForm(lambda u, v, _w: c * dot(grad(u), grad(v))), basis)
    carrying = (
        basis
        if source_elements is None
        else skfem.Basis(mesh, skfem.ElementTriP1(), elements=source_elements)
    )
    load = skfem.asm(skfem.LinearForm(lambda v, _w: s * v), carrying)
    fixed = np.zeros(basis.N)
    for name, nodes in sets.items():
        fixed[nodes] = values[name]
    dofs = np.concatenate([sets[name] for name in sets])
    u = skfem.solve(*skfem.condense(stiffness, load, x=fixed, D=dofs))
    residual = stiffness @ u - load
    uh = basis.interpolate(u)
    err = skfem.asm(skfem.Functional(lambda w: (w["uh"] - exact(*w.x)) ** 2), basis, uh=uh)
    size = skfem.asm(skfem.Functional(lambda w: exact(*w.x) ** 2), basis)
    return Solved(
        nodes=int(basis.N),
        rel_l2=float(np.sqrt(err / size)) if size > 0 else float(np.sqrt(err)),
        reactions={name: float(residual[nodes].sum()) for name, nodes in sets.items()},
        mesh=mesh,
    )
