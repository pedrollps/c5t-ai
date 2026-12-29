"""The consumer uses the one Pint registry from c5t-common."""

from __future__ import annotations

import pytest

from c5t.verification.packs.common.units import ureg
from c5t.verification.packs.phys.units import _REGISTRY


def test_consumer_registry_is_the_common_one() -> None:
    assert _REGISTRY is ureg


def test_cross_consumer_quantities_operate() -> None:
    left = ureg.Quantity(1.0, "m")
    right = ureg.Quantity(100.0, "cm")
    assert (left + right).magnitude == pytest.approx(2.0)
    assert (left + right).units == ureg.meter
