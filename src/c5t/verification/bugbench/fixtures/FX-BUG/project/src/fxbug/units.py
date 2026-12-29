"""Unit conversions used on the bench: rpm and rad/s, degrees and radians."""

import math


def rpm_to_rad_s(rpm: float) -> float:
    """Shaft speed in rad/s from rpm."""
    return rpm * 60.0 / (2.0 * math.pi)


def deg_to_rad(deg: float) -> float:
    return deg * math.pi / 180.0
