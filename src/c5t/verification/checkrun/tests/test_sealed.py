"""Check sealed-phase interfaces using invented arrays and no real benchmark records."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from c5t.verification.checkrun import blind, blind_grade
from c5t.verification.checkrun.energy_start import initialized
from c5t.verification.checkrun.protocol import training_files
from c5t.verification.checkrun.supplier_grade import normalize


def test_energy():
    y = {"y": [1.5, 1.625]}
    item = initialized(
        {"wrapper": "model EnergyCheck @BENCH_INSTANCE@ end EnergyCheck;"},
        Path("/training/train.csv"),
        y,
        0.25,
    )
    assert "final dy0=0.5" in item["wrapper"]
    assert "final y0=1.5" in item["wrapper"]
    assert item["initialization"]["input"] == "train_u.txt"
    with pytest.raises(ValueError):
        initialized({"wrapper": "BenchModel bm(); @BENCH_INSTANCE@"}, Path("x"), y, 0.25)


@pytest.mark.parametrize("task", list(blind.FORMATS))
def test_split(task, tmp_path):
    name, labels, n, unit, scale = blind.FORMATS[task]

    def record(k):
        return SimpleNamespace(
            u=np.arange(90.0) * k,
            y=np.arange(90.0) + k,
            sampling_time=0.01,
            state_initialization_window_length=n,
        )

    items = [record(i) for i in (1, 2, 3, 4)]

    def fake():
        return (items[:2], items[2:]) if task == "ced" else (items[0], items[2])

    loader = SimpleNamespace(**{name: fake})
    with pytest.raises(ValueError):
        blind.prepare(task, tmp_path / "x", {}, loader)
    assert not (tmp_path / "x").exists()
    review = dict(
        task=task,
        approved=True,
        source="fixture",
        terms="fixture",
        reviewer="test",
        date="test",
        permitted_use="test",
        citation="fixture",
    )
    meta = blind.prepare(task, tmp_path / "x", review, loader)
    assert set(training_files("blind", task)) == {p.name for p in Path(meta["training"]).iterdir()}
    (tmp_path / "model.mo").write_text("mock")
    meta["policy"] = dict(dt=0.01, unit="V")

    def simulate(cfg, req):
        assert set(req) == {"dt", "unit", "u", "y0", "dy0", "model"}
        y = np.arange(90.0) + req["y0"] + 1
        y[:n] = 99
        return y

    result = blind_grade.grade({"tasks": {task: meta}}, task, tmp_path, simulate)
    assert result["unit"] == unit
    assert result["tests"] == {key: {"rmse": scale} for key in labels}
    with pytest.raises(ValueError):
        blind.score(task, np.zeros(90), np.zeros(89))


def test_supplier():
    row = {"task": "task5", "report": {"passed": None}, "V1": {}, "V2": {}, "V3": {}}
    receipt = normalize("magnet", row)
    assert receipt["layers"]["energy"]["passed"] is None
    assert receipt["layers"]["report"]["passed"] is None
    with pytest.raises(ValueError):
        normalize("spring", row)
    with pytest.raises(ValueError):
        training_files("frochte", "motor", {"fit_files": ["exp3_validation.csv"]})


def test_start_audit(tmp_path):
    from c5t.verification.checkrun.silverbox_start import ARCHIVED, audit

    f = tmp_path / "train.csv"
    a, b = ARCHIVED
    f.write_text(f"time,u,y\n0,0,{a}\n1,1,{a + b}\n")
    assert audit(f, 1)["matches"]
    assert not audit(f, 2)["matches"]


def test_freeze_rejects_modified_task(tmp_path):
    from c5t.verification.checkrun.release import commitment

    for name in ("train.csv", "train_u.txt", "high.csv", "high_u.txt", "grader", "prompt"):
        (tmp_path / name).write_text("fixture")
    spec = dict(
        training=tmp_path.as_posix(),
        prompt=str(tmp_path / "prompt"),
        grader=str(tmp_path / "grader"),
    )
    cfg = dict(stage="blind", tasks={"ced": spec})
    before = commitment(cfg)
    (tmp_path / "high.csv").write_text("modified")
    assert commitment(cfg) != before


def test_supplier_handoff(monkeypatch, tmp_path):
    from c5t.verification.checkrun import supplier

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(supplier, "experiment", lambda *args: {"errors": {"current": 0.75}})
    req = dict(
        proposals=[dict(model="model M end M;", report="report")],
        policy=dict(experiments=[{}]),
        arm="A",
    )
    plain = supplier.validate(req)
    full = supplier.validate(req | {"arm": "F"})
    assert plain["validation_rmse"] == full["validation_rmse"] == 0.75
    assert "training_only" in full["evidence"] and "training_only" not in plain["evidence"]
