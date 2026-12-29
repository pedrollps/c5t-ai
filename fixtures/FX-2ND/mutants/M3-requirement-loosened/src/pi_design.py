"""PI loop on the plant b/s, designed by matching the standard second-order polynomial.

Controller: u = Kp*(r_f - y) + Ki*integral(r_f - y) with the set-point prefilter
r_f = Ki/(Kp*s + Ki)*r, so the closed loop is exactly w_n^2 / (s^2 + 2*zeta*w_n*s + w_n^2).
"""

import math

B = 2.0  # plant gain, P(s) = b/s
WN = 10.0  # rad/s
OVERSHOOT_MAX = 0.40  # requirement: step overshoot <= 40 %
ZETA = 0.3  # design choice: faster rise


def pi_gains(zeta, wn, b):
    """Kp, Ki that make s^2 + b*Kp*s + b*Ki equal s^2 + 2*zeta*wn*s + wn^2."""
    return 2 * zeta * wn / b, wn**2 / b


def overshoot(zeta):
    """Step overshoot (fraction) of w_n^2 / (s^2 + 2*zeta*w_n*s + w_n^2), 0 < zeta < 1."""
    return math.exp(-math.pi * zeta / math.sqrt(1 - zeta**2))


def zeta_for_overshoot(os_max):
    """Smallest zeta whose step overshoot is os_max."""
    log = math.log(os_max)
    return -log / math.sqrt(math.pi**2 + log**2)
