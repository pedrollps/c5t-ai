"""Names vulture reports as unused but which are read elsewhere: dataclass fields
read through dataclasses.asdict, an attribute SciPy reads on event functions, and
closed forms the tests use. Pass this file to vulture together with src/."""

from types import SimpleNamespace

from c5t.verification.packs.optimization import exact
from c5t.verification.packs.optimization.cma_search import CmaRun
from c5t.verification.packs.optimization.morris_run import MorrisRun

CmaRun.f
MorrisRun.mu_star_conf
exact.msd_overshoot
exact.msd_t_peak
SimpleNamespace().terminal  # set on the solve_ivp event function in systems.py
