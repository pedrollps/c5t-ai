"""Require an existing decision before the presence stub writes any receipt."""

from contextlib import closing

import pytest

from c5t.core import db
from c5t.decisions.records import presence


def test_unknown_decision(tmp_path):
    with closing(db.connect(tmp_path / "decisions.db")) as conn:
        db.migrate(conn)
        with pytest.raises(ValueError, match="decision missing not found"):
            presence.issue_receipt(conn, "missing", "O-1", actor_id="reviewer")
        assert conn.execute("SELECT count(*) FROM presence_receipts").fetchone()[0] == 0
