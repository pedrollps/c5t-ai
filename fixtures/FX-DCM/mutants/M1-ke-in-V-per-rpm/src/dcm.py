"""Permanent-magnet DC motor: electrical and mechanical equations, steady state, torque line."""

# CTMS "DC Motor Speed: System Modeling" values, all SI. In SI, k_t [N*m/A] = k_e [V*s/rad].
PARAMS = {"J": 0.01, "b": 0.1, "kt": 0.01, "ke": 0.0010472, "R": 1.0, "L": 0.5}  # ke: datasheet
UNITS = {"J": "kg*m**2", "b": "N*m*s/rad", "kt": "N*m/A", "ke": "V/rpm", "R": "ohm", "L": "H"}


def derivatives(i, w, v, p):
    """(di/dt, dw/dt) of L*i' = V - R*i - ke*w and J*w' = kt*i - b*w."""
    di = (v - p["R"] * i - p["ke"] * w) / p["L"]
    dw = (p["kt"] * i - p["b"] * w) / p["J"]
    return di, dw


def steady_speed(v, p):
    """Steady-state speed w_ss = kt*V / (R*b + kt*ke)."""
    return p["kt"] * v / (p["R"] * p["b"] + p["kt"] * p["ke"])


def stall_torque(v, p):
    """Torque at w = 0: T_stall = kt*V/R."""
    return p["kt"] * v / p["R"]


def no_load_speed(v, p):
    """Speed at zero torque with b = 0: w0 = V/ke."""
    return v / p["ke"]


def torque_at(w, v, p):
    """Torque-speed line T(w) = T_stall*(1 - w/w0)."""
    return stall_torque(v, p) * (1 - w / no_load_speed(v, p))
