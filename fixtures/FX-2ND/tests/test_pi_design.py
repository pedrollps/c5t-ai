from pi_design import B, OVERSHOOT_MAX, WN, ZETA, overshoot, pi_gains, zeta_for_overshoot


def test_pi_gains_are_7_and_50():
    kp, ki = pi_gains(ZETA, WN, B)
    assert round(kp, 12) == 7.0 and round(ki, 12) == 50.0


def test_textbook_overshoots():
    assert round(100 * overshoot(0.7), 1) == 4.6
    assert round(100 * overshoot(0.3), 1) == 37.2


def test_zeta_for_5_percent_is_0_690():
    assert round(zeta_for_overshoot(0.05), 3) == 0.690


def test_design_meets_requirement():
    assert ZETA >= zeta_for_overshoot(OVERSHOOT_MAX)
