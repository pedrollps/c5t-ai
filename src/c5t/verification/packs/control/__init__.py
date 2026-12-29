"""Deterministic control checks over the c5t-common contract.

v0.1a is three pure-Python checks with one runtime dependency, python-control:
margins (``control.gain_margin``, ``control.phase_margin``) and rank
(``control.rank``). Margins are gated on closed-loop stability; rank needs
caller-declared tolerances and a Krylov/PBH agreement. v0.1b adds
Kalman parity against filterpy (``control.kalman_parity``) and interlock
satisfiability with Z3 (``control.interlock``). v0.2 adds discrete-time STL
robustness of a step response (``control.stl``) and a Lyapunov LMI certificate via CVXPY
(``control.lyapunov_lmi``). Every check returns an
``OracleResult`` and never raises for bad input.
"""

from .cbf import CBF_CHECK_ID, check_cbf
from .discrete import DISCRETE_LYAPUNOV_CHECK_ID, check_lyapunov_discrete
from .interlock import INTERLOCK_CHECK_ID, SORTS, check_interlock
from .kalman import KALMAN_CHECK_ID, check_kalman_parity
from .lyapunov import LYAPUNOV_CHECK_ID, check_lyapunov_lmi
from .margins import (
    GAIN_MARGIN_CHECK_ID,
    PHASE_MARGIN_CHECK_ID,
    check_gain_margin,
    check_phase_margin,
)
from .rank import KINDS, RANK_CHECK_ID, check_rank
from .stl import STL_CHECK_ID, STLSpec, check_stl

__all__ = [
    "CBF_CHECK_ID",
    "DISCRETE_LYAPUNOV_CHECK_ID",
    "GAIN_MARGIN_CHECK_ID",
    "INTERLOCK_CHECK_ID",
    "KALMAN_CHECK_ID",
    "KINDS",
    "LYAPUNOV_CHECK_ID",
    "PHASE_MARGIN_CHECK_ID",
    "RANK_CHECK_ID",
    "SORTS",
    "STL_CHECK_ID",
    "STLSpec",
    "check_cbf",
    "check_gain_margin",
    "check_interlock",
    "check_kalman_parity",
    "check_lyapunov_discrete",
    "check_lyapunov_lmi",
    "check_phase_margin",
    "check_rank",
    "check_stl",
]

__version__ = "0.1.0a1"
