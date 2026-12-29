"""Names vulture can't see being used."""

from c5t.execution.gateway.routing import Decision

Decision.source  # dataclass field, read through asdict() and dataclasses.replace()
