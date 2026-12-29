"""Names vulture can't see being used."""

from c5t.decisions.meeting.decision import Approver
from c5t.decisions.meeting.requirements import RequirementBook
from c5t.decisions.meeting.tests import test_stage_claims

Approver.RULE  # an approver kind, chosen on the command line by its value ("rule")
RequirementBook.effective  # what the judge reads for a requirement (never a worktree copy)
test_stage_claims.fake_checks  # a pytest fixture, named in usefixtures
