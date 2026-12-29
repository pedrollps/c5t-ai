"""The eCVT pack's checks by id, as the judge calls them."""

from .equations import check_equations
from .reengage import check_reengage
from .seeds import check_seeds
from .units import check_units

CHECKS = {
    "ecvt.units": check_units,
    "ecvt.seeds": check_seeds,
    "ecvt.reengage": check_reengage,
    "ecvt.equations": check_equations,
}
