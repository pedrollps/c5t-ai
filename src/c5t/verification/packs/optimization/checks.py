"""Registry of the checks the judge calls: each takes the JSON input, returns a CheckResult."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from c5t.verification.packs.optimization.check_cma import check_cma
from c5t.verification.packs.optimization.check_morris import check_morris
from c5t.verification.packs.optimization.result import CheckResult

Check = Callable[[Mapping[str, Any]], CheckResult]

CHECKS: dict[str, Check] = {
    "optimization.cma": check_cma,
    "optimization.morris": check_morris,
}
