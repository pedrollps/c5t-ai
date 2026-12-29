"""Names vulture reports as unused but which are read through dataclasses.asdict
or by callers outside this pack (the judge, the receipt). Pass this file to vulture
together with src/."""

from c5t.verification.packs.model.compare import Comparison
from c5t.verification.packs.model.result import Meta

Comparison.at_time
Comparison.peak_reference
Meta.tool
Meta.tool_version
Meta.licence
from c5t.verification.packs.model.tests.test_dcm import TestWithRtamt  # noqa: E402

TestWithRtamt._rtamt  # pytest autouse fixture
