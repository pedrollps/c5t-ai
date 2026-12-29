"""The reasoning pack's checks by id, as the judge calls them."""

from .requirements import check_requirements
from .rules import check_rules

CHECKS = {
    "reason.requirements": check_requirements,
    "reason.rules": check_rules,
}
