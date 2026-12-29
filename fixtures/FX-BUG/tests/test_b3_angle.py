import math

from b3_angle import horizontal_component


def test_sixty_degrees_halves_the_speed():
    assert math.isclose(horizontal_component(10.0, 60.0), 5.0, rel_tol=1e-12)


def test_vertical_has_no_horizontal_part():
    assert abs(horizontal_component(10.0, 90.0)) < 1e-12
