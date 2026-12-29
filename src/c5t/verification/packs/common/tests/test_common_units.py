"""The shared Pint registry and its contract helpers."""

from __future__ import annotations

import pytest

from c5t.verification.packs.common.units import (
    UnitError,
    close_quantities,
    parse_unit,
    same_dimension,
    to_si,
    ureg,
)


def test_registry_is_a_single_shared_instance() -> None:
    assert parse_unit("m/s")._REGISTRY is ureg


def test_unit_alias_and_si_conversion() -> None:
    assert same_dimension("m/s", "meter/second")
    assert to_si(1.0, "km/h") == pytest.approx(1000.0 / 3600.0)


def test_invalid_units_are_refused_and_offset_units_are_absolute() -> None:
    with pytest.raises(UnitError, match="Pint can parse"):
        parse_unit("not_a_unit")
    assert to_si(20.0, "degC") == pytest.approx(293.15)


def test_close_quantities_is_dimensional() -> None:
    assert close_quantities(1.0, "m", 100.0, "cm", rtol=0.0, atol=1e-9)
    with pytest.raises(UnitError, match="different dimensions"):
        close_quantities(1.0, "m", 1.0, "s", rtol=1e-9, atol=1e-12)


def test_close_quantities_treats_an_offset_atol_as_a_delta() -> None:
    assert close_quantities(20.0, "degC", 20.5, "degC", rtol=0.0, atol=1.0, atol_unit="degC")
    assert close_quantities(293.15, "K", 20.0, "degC", rtol=0.0, atol=1.0, atol_unit="degC")
    assert not close_quantities(20.0, "degC", 22.0, "degC", rtol=0.0, atol=1.0, atol_unit="degC")


def test_close_quantities_refuses_zero_tolerances() -> None:
    with pytest.raises(UnitError, match="both be zero"):
        close_quantities(1.0, "m", 1.0, "m", rtol=0.0, atol=0.0)
