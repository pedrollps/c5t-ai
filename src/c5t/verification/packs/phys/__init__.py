"""Physical checks over the c5t-common contract."""

from .convergence import CONVERGENCE_CHECK_ID, check_convergence
from .energy import CHECK_ID as ENERGY_CHECK_ID
from .energy import POWER_CHECK_ID, check_energy_balance, check_power_balance
from .equations import CHECK_ID as EQUATIONS_CHECK_ID
from .equations import SPEC_CHECK_ID, check_equation_equivalent, check_equation_spec
from .exact import (
    HEAT_CHECK_ID,
    MMS_CHECK_ID,
    MSD_CHECK_ID,
    RC_CHECK_ID,
    check_heat_mode,
    check_mms_heat_source,
    check_msd_response,
    check_rc_response,
)
from .kat import KAT_CHECK_ID, PENDING_KAT_SOURCES, PHYS_KATS, check_kat_manifest
from .tier1 import (
    ARITHMETIC_CHECK_ID,
    LIMITS_CHECK_ID,
    ORIGIN_CHECK_ID,
    ORIGINS,
    TWO_DERIVATIONS_CHECK_ID,
    check_arithmetic,
    check_limits,
    check_origin,
    check_two_derivations,
)
from .tier2 import (
    BITWISE_CHECK_ID,
    LIPSCHITZ_CHECK_ID,
    WELL_POSED_CHECK_ID,
    check_bitwise,
    check_lipschitz,
    check_well_posed,
)
from .units import CHECK_ID as UNITS_CHECK_ID
from .units import check_dimensions

__all__ = [
    "ARITHMETIC_CHECK_ID",
    "BITWISE_CHECK_ID",
    "CONVERGENCE_CHECK_ID",
    "ENERGY_CHECK_ID",
    "EQUATIONS_CHECK_ID",
    "HEAT_CHECK_ID",
    "KAT_CHECK_ID",
    "LIMITS_CHECK_ID",
    "LIPSCHITZ_CHECK_ID",
    "MMS_CHECK_ID",
    "MSD_CHECK_ID",
    "ORIGINS",
    "ORIGIN_CHECK_ID",
    "PENDING_KAT_SOURCES",
    "PHYS_KATS",
    "POWER_CHECK_ID",
    "RC_CHECK_ID",
    "SPEC_CHECK_ID",
    "TWO_DERIVATIONS_CHECK_ID",
    "UNITS_CHECK_ID",
    "WELL_POSED_CHECK_ID",
    "check_arithmetic",
    "check_bitwise",
    "check_convergence",
    "check_dimensions",
    "check_energy_balance",
    "check_equation_equivalent",
    "check_equation_spec",
    "check_heat_mode",
    "check_kat_manifest",
    "check_limits",
    "check_lipschitz",
    "check_mms_heat_source",
    "check_msd_response",
    "check_origin",
    "check_power_balance",
    "check_rc_response",
    "check_two_derivations",
    "check_well_posed",
]

__version__ = "0.1.0"
