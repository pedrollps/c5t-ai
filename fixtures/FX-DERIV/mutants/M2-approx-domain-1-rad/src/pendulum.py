"""Simple pendulum: derivation of the small-angle model and its period."""

import math

L, G = 1.0, 9.81  # m, m/s^2

# Derivation of the angular acceleration theta'' in SymPy syntax, one step per entry.
# An "equivalence" must hold everywhere; an "approximation" only on its declared domain.
DERIVATION = [
    {
        "id": "D1",
        "kind": "equivalence",
        "claim": "divide the torque balance m*L^2*theta'' = -m*g*L*sin(theta) by m*L^2",
        "from": "-(m*g*L*sin(theta))/(m*L**2)",
        "to": "-(g/L)*sin(theta)",
    },
    {
        "id": "D2",
        "kind": "approximation",
        "claim": "small angle: sin(theta) ~ theta",
        "from": "-(g/L)*sin(theta)",
        "to": "-(g/L)*theta",
        "domain": {"theta": [-1.0, 1.0]},
    },
]


def period(length, g):
    """Small-angle period T = 2*pi*sqrt(L/g) of theta'' = -(g/L)*theta."""
    return 2 * math.pi * (length / g) ** 0.5
