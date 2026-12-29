"""Verify snapshot boundaries, late rejection, immutable choices and worker teardown."""

from c5t.verification.checkrun.budget import Timeline, supervise


def test_snapshots(tmp_path):
    line = Timeline(0)
    line.submit(900, 2, b"one", b"report")
    line.submit(1801, 3, b"worse", b"report")
    line.submit(3000, 1, b"two", b"report")
    line.submit(4500, 0, b"late", b"report")
    rows = line.finish(tmp_path)
    assert rows["15"] is None
    assert [rows[str(i)]["validation_rmse"] for i in (30, 45, 60, 75)] == [2, 2, 1, 1]
    assert (tmp_path / "75/model.mo").read_bytes() == b"two"


def test_budget(tmp_path):
    class Worker:
        stopped = False

        def start(self, deadline):
            assert deadline == 4501

        def receive(self, remaining):
            assert remaining == 4500
            return 1, b"a", b"b"

        def stop(self):
            self.stopped = True

    worker = Worker()
    rows = supervise(worker, tmp_path / "run", iter([1, 1, 4502, 4502, 4502]).__next__)
    assert worker.stopped and not any(rows["snapshots"].values())
