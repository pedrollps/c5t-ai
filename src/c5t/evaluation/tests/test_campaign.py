"""Verify the protocol, masking, failure handling and numerical rubric."""

from time import monotonic
from uuid import uuid4

import pytest

from .. import campaign as api
from ..case import cases, grade, parse, prompt
from ..machines import Machines
from ..rehearsal import scripted
from ..session import run_arm


def test_protocol(tmp_path):
    root = tmp_path / "practice"
    ok, key = api.campaign(root, "scripted", 1, 60, True)
    assert ok, (root / "000-assisted/result.json").read_text()[:300]
    for name in ("meeting-state.json", "recall.json"):
        assert (root / "000-assisted" / name).exists()
    with pytest.raises(FileExistsError):
        api.campaign(root, "scripted", 1, 60, True)
    with pytest.raises(ValueError, match="live"):
        api.finalize(root, key, {})
    (root / "report.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        api.finalize(root, key, {})


def test_scores(tmp_path):
    for i in range(15):
        first, b, _ = cases(i)
        assert first.best() != b.best() and b.best()
        assert "limit_mA" not in prompt("plan", first, {})
        r = run_arm(tmp_path / str(i), "plain", i, "scripted", 30, scripted)
        assert grade(i, r["answers"], 0, 30)["automatic"] == pytest.approx(95)
        r["answers"]["revision"]["tau_s"] *= 2
        assert grade(i, r["answers"], 0, 30)["points"]["accuracy"] == 0


def test_invalid(tmp_path):
    with pytest.raises(ValueError):
        parse("plan", "{}", cases(0)[0])
    with pytest.raises(TimeoutError):
        Machines(tmp_path, "test", monotonic() - 1).remaining()
    r = run_arm(tmp_path / "bad", "plain", 0, "test", 10, lambda *_: ("invalid", {}))
    assert r["status"] == "failed" and "answers" not in r


def test_ratings(tmp_path, monkeypatch):
    def fake(*args):
        return scripted(*args)[0], dict(
            session_id=str(uuid4()), model=dict(reported="fixture"), usage={}
        )

    monkeypatch.setattr(api, "live", fake)
    root = tmp_path / "mock"
    ok, key = api.campaign(root, "fixture", 1, 60)
    assert ok
    ratings = {p.stem: 5 for p in (root / "review").glob("*.json")}
    assert len(ratings) == 2
    with pytest.raises(ValueError):
        api.finalize(root, key, {})
    report = api.finalize(root, key, ratings)
    assert report["same_model_confirmed"] and report["plain"]["mean"] > 95
