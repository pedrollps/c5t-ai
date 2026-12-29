import math

from dcm import PARAMS, derivatives, no_load_speed, stall_torque, steady_speed, torque_at


def test_known_answers_at_1_volt():
    assert math.isclose(stall_torque(1.0, PARAMS), 0.01, rel_tol=1e-12)
    assert math.isclose(no_load_speed(1.0, PARAMS), 100.0, rel_tol=1e-12)
    assert round(steady_speed(1.0, PARAMS), 4) == 0.0999


def test_steady_speed_is_an_equilibrium():
    w = steady_speed(1.0, PARAMS)
    i = PARAMS["b"] * w / PARAMS["kt"]
    di, dw = derivatives(i, w, 1.0, PARAMS)
    assert abs(di) < 1e-12 and abs(dw) < 1e-12


def test_torque_line_is_kt_times_v_minus_ke_w_over_r():
    p = PARAMS
    for w in (0.0, 25.0, 100.0):
        assert math.isclose(
            torque_at(w, 1.0, p), p["kt"] * (1.0 - p["ke"] * w) / p["R"], abs_tol=1e-15
        )
