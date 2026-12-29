"""Names vulture cannot see used: registry fields read only through evidence or by readers."""

from c5t.verification.packs.lean import registry

registry.Claim.fixture  # kept for Base B mapping and tests

from c5t.verification.packs.lean import propose_cli  # noqa: E402
from c5t.verification.packs.lean.proposal import ProposalResult  # noqa: E402

propose_cli.main  # console script c5t-lean-propose
ProposalResult.proposal_sha256  # read through dataclasses.asdict
