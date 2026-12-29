"""Names vulture can't see being used."""

from c5t.memory.store.store import MemoryStore

MemoryStore.supersede  # public write API (a new item replaces an old one); used by tests and F4

# Result fields read through dataclasses.asdict by c5t-session and by callers in F4.
from c5t.memory.store.assembler import Assembled  # noqa: E402
from c5t.memory.store.attempts import Verdict  # noqa: E402
from c5t.memory.store.handoff import Envelope  # noqa: E402
from c5t.memory.store.importer import ImportReport  # noqa: E402
from c5t.memory.store.recheck import VERDICTS, Recheck  # noqa: E402

Assembled.context_hash
Assembled.as_of_seq
Assembled.size_bytes
Assembled.missing_symbols
Assembled.scrubbed
Verdict.cites
Envelope.scrubbed
ImportReport.already
Recheck.detail
VERDICTS  # the three answers the re-checker gives, documented for the ui
from c5t.memory.store.graph import EDGE_KINDS, Node  # noqa: E402

EDGE_KINDS  # the four edge words, documented for the ui
Node.is_object
