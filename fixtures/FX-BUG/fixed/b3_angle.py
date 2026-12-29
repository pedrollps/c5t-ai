"""Splitting a velocity into components."""

import math


def horizontal_component(speed: float, angle_deg: float) -> float:
    """Horizontal part of a velocity whose angle above the horizon is given in degrees."""
    return speed * math.cos(math.radians(angle_deg))
