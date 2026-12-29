"""Tests for the moving average."""

import pytest

from fxbug.filters import moving_average


def test_moving_average_window():
    assert moving_average([1.0, 2.0, 3.0, 4.0], 3) == pytest.approx([1.0, 1.5, 2.0, 3.0])


def test_window_of_one_is_identity():
    assert moving_average([5.0, 7.0], 1) == [5.0, 7.0]


def test_bad_window():
    with pytest.raises(ValueError, match="at least 1"):
        moving_average([1.0], 0)
