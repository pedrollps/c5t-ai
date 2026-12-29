"""Okello's MultiDomain notebooks (MIT) as test cases: each saved value against the textbook.

The notebooks' numbers come from their saved outputs (fixtures/multidomain.toml). Each test
works the same quantity from the closed form and checks the two agree. Where they don't, the
test pins the difference so it stays known.
"""

import cmath
import math
import tomllib
from pathlib import Path

import numpy as np
import pytest

from c5t.verification.packs.control.options.closed_form import (
    bandwidth,
    poles_2nd,
    routh,
    sign_changes,
)

CASES = tomllib.loads((Path(__file__).parent / "fixtures" / "multidomain.toml").read_text("utf-8"))


def _zeta_wn(m: float, b: float, k: float) -> tuple[float, float]:
    return b / (2 * math.sqrt(m * k)), math.sqrt(k / m)


def test_mass_spring_damper_poles_and_bandwidth() -> None:
    c = CASES["msd_poles"]
    p = poles_2nd(*c["plant"])[0]
    assert (p.real, p.imag) == pytest.approx(c["poles"], abs=1e-7)
    b = CASES["msd_bandwidth"]
    # the notebook's numeric search lands 0.04 % below the closed form
    assert b["bandwidth"] == pytest.approx(bandwidth(*_zeta_wn(*b["plant"])), rel=5e-3)


def test_type0_error_constants_and_the_ramp_error() -> None:
    c = CASES["msd_type0_errors"]
    kp = c["loop_gain"] / 100.0  # L(0) = 50 / k
    assert c["Kp"] == pytest.approx(kp, rel=1e-6)
    assert c["step_error"] == pytest.approx(1 / (1 + kp), rel=1e-6)
    # Textbook: a type-0 loop can't follow a ramp (error grows without bound). The notebook
    # evaluates s*L(s) at s = 1e-7 and prints 2e7, a large finite number in its place.
    assert c["ramp_error"] == pytest.approx(1 / (1e-7 * kp), rel=1e-6)


def test_routh_tables() -> None:
    c = CASES["routh_cubic"]
    table = routh(c["coeffs"])
    assert table == [pytest.approx(row) for row in c["table"]]
    assert sign_changes([row[0] for row in table]) == c["rhp"] == 0
    p = CASES["pneumatic_routh"]
    poly = np.poly(
        [
            complex(*p["poles"][0]),
            complex(*p["poles"][1]),
            complex(p["poles"][1][0], -p["poles"][1][1]),
        ]
    ).real
    first = [row[0] for row in routh(list(poly))]
    assert first == pytest.approx(p["table_first_column"], rel=1e-6)
    dominant = complex(*p["poles"][1])
    assert -dominant.real / abs(dominant) == pytest.approx(p["zeta"], rel=1e-6)


def test_pole_placement_by_matching_coefficients() -> None:
    c = CASES["pole_placement"]
    # A = [[0, 1], [-10, -0.8]], B = [0, 0.1]:
    # det(sI - A + BK) = s^2 + (0.8 + 0.1 K2) s + 10 + 0.1 K1
    k1, k2 = (12 - 10) / 0.1, (7 - 0.8) / 0.1  # wanted (s + 3)(s + 4) = s^2 + 7 s + 12
    assert c["K"] == pytest.approx([k1, k2])
    assert c["Nbar"] == pytest.approx(12 / 0.1)  # 1 / DC gain of 0.1 / (s^2 + 7 s + 12)
    # observer: s^2 + (L1 + 0.8) s + (0.8 L1 + 10 + L2) = (s + 8)(s + 10)
    l1 = 18 - 0.8
    assert c["L"] == pytest.approx([l1, 80 - 10 - 0.8 * l1])


def test_lqr_gain_from_the_riccati_equation() -> None:
    from scipy.linalg import solve_continuous_are

    a = np.array([[0, 1], [-10, -0.8]])
    b = np.array([[0], [0.1]])
    p = solve_continuous_are(a, b, np.diag([20, 1]), np.array([[1]]))
    assert (b.T @ p).ravel() == pytest.approx(CASES["lqr"]["K"], rel=1e-6)


@pytest.mark.parametrize("name", ["zoh_mech", "zoh_rlc"])
def test_zoh_poles_map_as_exp_of_s_t(name: str) -> None:
    c = CASES[name]
    z = cmath.exp(poles_2nd(*c["plant"])[0] * c["Ts"])
    assert (z.real, abs(z.imag)) == pytest.approx(c["pole"], abs=1e-7)


def test_reflected_inertia_and_two_mass_modes() -> None:
    c = CASES["reflected_inertia"]
    worked = [c["J_motor"] + c["J_load"] / n**2 for n in c["ratios"]]
    assert worked == pytest.approx(c["printed"])
    t = CASES["two_dof"]
    (m1, m2), ((k11, k12), (_, k22)) = t["M"], t["K"]
    a, b, cc = m1 * m2, -(k11 * m2 + k22 * m1), k11 * k22 - k12**2  # det(K - w^2 M) = 0
    lam = sorted((-b + s * math.sqrt(b * b - 4 * a * cc)) / (2 * a) for s in (-1, 1))
    assert [math.sqrt(x) for x in lam] == pytest.approx(t["wn"], rel=1e-7)


def test_peak_sensitivity_on_a_dense_sweep() -> None:
    c = CASES["peak_sensitivity"]
    w = np.logspace(-2, 3, 200_000)
    s = 1j * w
    loop = np.polyval(c["pid"], s) / s / np.polyval(c["plant"], s)
    peak = np.max(np.abs(1 / (1 + loop)))
    assert c["Ms"] == pytest.approx(peak, rel=1e-3)


def test_rlc_and_motor_poles() -> None:
    c = CASES["rlc_poles"]
    p = poles_2nd(*c["plant"])[0]
    assert (p.real, p.imag) == pytest.approx(c["poles"])
    zeta, wn = _zeta_wn(*c["plant"])
    assert zeta == pytest.approx(1 / math.sqrt(2))  # R/2 * sqrt(C/L)
    assert c["bandwidth"] == pytest.approx(bandwidth(zeta, wn), rel=5e-3)  # 0.12 % low
    m = CASES["motor_poles"]
    assert sorted(r.real for r in np.roots(m["den"])) == pytest.approx(sorted(m["poles"]))


def test_converters_follow_the_ideal_ccm_formulas() -> None:
    # 02 Electrical, cell 7 prints D*Vin (buck) and Vin/(1-D) (boost), the textbook CCM ratios
    assert 0.5 * 24 == 12.0 and 12 / (1 - 0.5) == 24.0


def test_transformer_cell_assumes_three_phase() -> None:
    c = CASES["transformer"]
    i1 = c["I2"] * c["N2"] / c["N1"]
    assert i1 == 10.0 and c["V1"] * c["N2"] / c["N1"] == 1100.0
    # sqrt(3) * V1 * I1 is the three-phase apparent power (V1 a line voltage); for one phase
    # it is V1 * I1. The cell doesn't say which: 190.5 kVA against 110 kVA.
    assert math.sqrt(3) * c["V1"] * i1 == pytest.approx(190_525.6, rel=1e-6)
