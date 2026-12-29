"""Names vulture can't see being used (Protocol members, dataclass fields read by tests)."""

from c5t.execution.harness.runner import Bridge

Bridge.name
Bridge.extra_protected
