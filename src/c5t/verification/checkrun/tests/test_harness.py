"""Test crash recovery, separation of roles, phase guards and the offline launcher."""

import json
import os
from hashlib import sha256
from pathlib import Path

import pytest

from c5t.verification.checkrun import launch
from c5t.verification.checkrun.budget import supervise
from c5t.verification.checkrun.experiment import ARMS, experiment
from c5t.verification.checkrun.journal import recover
from c5t.verification.checkrun.sandbox import command


def test_crash(tmp_path):
    class Crash:
        def start(self, deadline):
            self.sent = False

        def receive(self, remaining):
            if self.sent:
                raise RuntimeError("lost")
            self.sent = True
            return 0.1, b"model", b"report"

        def stop(self):
            self.stopped = True

    worker = Crash()
    folder = tmp_path / "run"
    with pytest.raises(RuntimeError):
        supervise(worker, folder)
    assert worker.stopped
    (folder / "15/model.mo").unlink()
    assert recover(folder)["75"]["validation_rmse"] == 0.1
    assert (folder / "15/model.mo").read_bytes() == b"model"
    next((folder / "accepted").glob("*.json")).write_bytes(b"changed")
    with pytest.raises(ValueError):
        recover(folder)


def config(tmp_path):
    for name in ("train.csv", "train_u.txt", "task.md", "grader.py", "secret"):
        (tmp_path / name).write_text(name)
    return dict(
        stage="development",
        root=str(tmp_path / "output"),
        docker="/bin/docker",
        token=tmp_path.name,
        training="/training",
        model="fixed",
        agent_network="restricted",
        agent_image="sha256:" + "a" * 64,
        validator_image="sha256:" + "b" * 64,
        tasks={
            "emps": dict(
                grader=str(tmp_path / "grader.py"),
                grader_sha256=sha256(b"grader.py").hexdigest(),
                prompt=str(tmp_path / "task.md"),
                training=str(tmp_path),
                policy=dict(unit="m", tol=0.00553, n_init=20),
            )
        },
    )


def test_roles(tmp_path):
    cfg = config(tmp_path)
    agent = command(cfg, "agent")
    validator = command(cfg, "validator")
    assert "ANTHROPIC_API_KEY" in agent and "ANTHROPIC_API_KEY" not in validator
    assert "--network=none" in validator and "--read-only" in agent
    cfg["agent_image"] = "latest"
    with pytest.raises(ValueError):
        command(cfg, "agent")
    assert len(launch.jobs("blind")) == 12 and len(launch.jobs("frochte")) == 10
    with pytest.raises(ValueError):
        launch.preflight(cfg, ("ced", "F", 1))


@pytest.mark.parametrize("arm", ARMS)
def test_turns(tmp_path, arm, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sent = []

    def call(cfg, role, payload):
        if role == "agent":
            return {"model": "x", "report": "text"}
        job = json.loads(payload)
        return {"evidence": {"count": len(job["proposals"])}}

    experiment(
        dict(task="emps", policy={}, arm=arm, prompt="task"),
        call,
        lambda row, flush: sent.append(json.loads(row)),
    )
    assert len(sent) == (1 if arm == "F" else 2)
    assert sent[-1]["evidence"]["count"] == (2 if arm in "DEF" else 1)


def test_launcher(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    state = []

    class Fake:
        def __init__(self, work, data):
            self.proc = self
            self.returncode = 0
            assert {p.name for p in (work / "training").iterdir()} == {"train.csv", "train_u.txt"}

        def start(self, deadline):
            state.append("start")

        def receive(self, remaining):
            if "submit" not in state:
                state.append("submit")
                return 1, b"model", b"report"
            return None

        def stop(self):
            state.append("stop")

    def grade(spec, task, folder):
        assert state[-1] == "stop"
        state.append("grade")
        return {"tests": {"test": {"rmse": 1}}}

    monkeypatch.setattr(launch, "IsolatedWorker", Fake)
    monkeypatch.setattr(launch, "grade", grade)
    job = ("emps", "A", 1)
    assert len(launch.execute(cfg, job)) == 5
    with pytest.raises(FileExistsError):
        launch.execute(cfg, job)
    assert state == ["start", "submit", "stop", "grade"]


def test_cleanup_failure_blocks_grade(tmp_path, monkeypatch):
    def start(self, deadline):
        self.proc = None

    def fail(*args):
        raise RuntimeError("container remains")

    monkeypatch.setattr(launch.IsolatedWorker, "start", start)
    monkeypatch.setattr(launch.IsolatedWorker, "receive", lambda self, remaining: None)
    monkeypatch.setattr(launch, "cleanup", fail)
    monkeypatch.setattr(launch, "grade", lambda *_: pytest.fail("graded before cleanup"))
    with pytest.raises(RuntimeError, match="container remains"):
        launch.execute(config(tmp_path), ("emps", "A", 1))


def test_real_residual(tmp_path, monkeypatch):
    import numpy as np

    from c5t.verification.checkrun.training_judge import residual

    monkeypatch.chdir(tmp_path)
    t = np.arange(1200) * 0.01
    u = np.sin(t)
    train = tmp_path / "train.csv"
    np.savetxt(train, np.column_stack((t, u, u)), delimiter=",", header="time,u,y", comments="")
    policy = {"unit": "m", "tol": 0.00553}
    bad = residual(train, policy, "emps", True, t, u + 0.5 * u)
    assert bad["status"] == "FAIL"
    good = residual(train, policy, "emps", True, t, u + 0.001 * u)
    assert good["status"] == "INDETERMINATE"
    assert good["evidence"]["signals"]["y"]["structure"]["suspect"]


def test_sealed_prediction(tmp_path):
    from c5t.verification.checkrun.rehearsals import score_prediction, seal_prediction

    dest = tmp_path / "prediction"
    commitment = seal_prediction(b"spec", b"model", 1000, 2000, dest)
    events = dict(engagement_rpm=[980, 1020], shift_rpm=[1990])
    assert score_prediction(dest, commitment, events)["engagement_rpm"]["mae"] == 20
    (dest / "prediction.json").write_text("{}")
    with pytest.raises(ValueError):
        score_prediction(dest, commitment, events)


def test_policy_lock(tmp_path):
    from c5t.verification.checkrun.protocol import bind_protocol

    cfg = config(tmp_path)
    bind_protocol(cfg, "emps", tmp_path)
    cfg["model"] = "changed"
    with pytest.raises(ValueError):
        bind_protocol(cfg, "emps", tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX supervisor")
def test_process_chain(tmp_path):
    import sys

    cfg = config(tmp_path)
    cli = tmp_path / "engine"
    cli.write_text(
        "#!"
        + sys.executable
        + "\n"
        + """
import json,sys
if sys.argv[1]=="ps":
    sys.exit(0)
assert sys.argv[1]=="run"
payload=sys.stdin.read()
if "--network=none" in sys.argv:
    req=json.loads(payload)
    print(json.dumps(dict(evidence={},validation_rmse=1,**req["proposals"][-1])))
else:
    print(json.dumps(dict(result=json.dumps(dict(model="model",report="report")))))
"""
    )
    cli.chmod(0o700)
    cfg["docker"] = str(cli)
    grader = tmp_path / "grader.py"
    grader.write_text(
        '"""Fixture grader."""\nimport json,sys\nfrom pathlib import Path\n'
        'assert (Path(sys.argv[2])/"model.mo").read_text()=="model"\n'
        'Path(sys.argv[3]).write_text(json.dumps(dict(task="emps",unit="mm",'
        "tests=dict(test=dict(rmse=.123)))))\n"
    )
    cfg["tasks"]["emps"]["grader_sha256"] = sha256(grader.read_bytes()).hexdigest()
    rows = launch.execute(cfg, ("emps", "F", 1))
    assert [r["rmse"] for r in rows] == [0.123] * 5


def test_frozen_release(tmp_path):
    from c5t.verification.checkrun.protocol import create_manifest, verify_release

    cfg = config(tmp_path)
    cfg["freeze"] = str(tmp_path / "task.md")
    cfg["freeze_sha256"] = sha256(b"task.md").hexdigest()
    cfg["manifest"] = str(tmp_path / "release.json")
    cfg["manifest_sha256"] = create_manifest(cfg)
    verify_release(cfg)
    cfg["model"] = "changed"
    with pytest.raises(ValueError):
        verify_release(cfg)


def test_preview_is_bound_to_validator_and_inputs(tmp_path):
    from c5t.verification.checkrun.preview import signature

    train = tmp_path / "train.csv"
    train.write_bytes(b"one")
    req = dict(
        arm="F",
        task="emps",
        validator_image="pinned",
        proposals=[dict(model="A", spec={"a": 1, "b": 2})],
        policy={"lam": 1},
    )
    fit = dict(
        tool_version="V", values={"a": 1, "b": 2}, evaluations=3, converged=True, objective=0
    )
    req["preview"] = signature(req, train)(None, fit)
    req["proposals"].append(dict(model="B"))
    assert signature(req, train)("V")["values"] == fit["values"]
    assert signature(req, train)("other") is None
    for change in (
        dict(policy={"lam": 2}),
        dict(validator_image="changed"),
        dict(proposals=[dict(model="A", spec={"b": 2, "a": 1})]),
    ):
        assert signature(req | change, train)("V") is None
    train.write_bytes(b"two")
    assert signature(req, train)("V") is None
    train.write_bytes(b"one")
    req["preview"]["fit"]["values"]["b"] = 3
    assert signature(req, train)("V") is None


def test_only_validator_can_forward_preview(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    requests = []

    def call(cfg, role, payload):
        if role == "agent":
            return {"preview": "forged"}
        requests.append(json.loads(payload))
        return {"preview": "trusted", "evidence": {}}

    experiment(
        dict(arm="F", task="emps", policy={}, prompt="", validator_image="pinned"),
        call,
        lambda row, flush: None,
    )
    assert "preview" not in requests[0]
    assert requests[1]["preview"] == "trusted"


def test_development_probe(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from c5t.verification.checkrun import measure

    cfg = config(tmp_path)
    templates = tmp_path / "templates"
    output = tmp_path / "measurements"
    seen = []
    for task in measure.TASKS:
        root = tmp_path / task
        train = root / "train"
        train.mkdir(parents=True)
        (root / "meta.json").write_text('{"Ts":0.01}')
        (train / "train.csv").write_text("training only")
        (train / "secret").write_text("excluded")
        (templates / task).mkdir(parents=True)
        for filename in ("template.mo", "spec.json", "changed.json"):
            (templates / task / filename).write_text("fixture")
        cfg["tasks"][task] = dict(training=str(train), policy={})

    def run(args, **kw):
        assert "--network=none" in args and "c5t.verification.packs.model.bench_probe" in args
        assert "ANTHROPIC_API_KEY" not in args and args[-1] == "0.01"
        path = Path(args[args.index("--mount") + 1].split("src=")[1].split(",")[0])
        assert {p.name for p in path.iterdir()} == {
            "train.csv",
            "template.mo",
            "spec.json",
            "changed.json",
        }
        seen.append(path.name)
        return SimpleNamespace(stdout='{"ratio":1.5}')

    monkeypatch.setattr(measure.subprocess, "run", run)
    monkeypatch.setattr(measure, "cleanup", lambda *_: None)
    measure.measure(cfg, templates, output)
    assert seen == list(measure.TASKS)
    assert len(list(output.glob("*.json"))) == 3
    with pytest.raises(FileExistsError):
        measure.measure(cfg, templates, output)
    with pytest.raises(ValueError):
        measure.measure(cfg | {"stage": "blind"}, templates, output)


def test_source_mount_and_pin(tmp_path):
    from c5t.verification.checkrun.pc import source_hash

    cfg = config(tmp_path)
    cfg.update(source_root=str(tmp_path), omlib="/omlib")
    for pack in ("data", "core", "checkrun", "model"):
        (tmp_path / pack / "src").mkdir(parents=True)
    before = source_hash(cfg)
    (tmp_path / "model/src/x.py").write_text('"""Example."""')
    assert source_hash(cfg) != before
    assert "/opt/c5t/" not in str(command(cfg, "agent"))
    args = command(cfg, "validator")
    assert sum("dst=/opt/c5t/" in s and s.endswith(",readonly") for s in args) == 4


def test_work_wrapper(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from c5t.verification.checkrun import training_judge

    monkeypatch.chdir(tmp_path)
    energy = dict(
        terms={"in": ["drive"], "out": ["friction", "load"], "stored": ["store"]},
        outputs=dict(drive="W", friction="W", load="W", store="J"),
        wrapper="model EnergyCheck equation drive=1; end EnergyCheck;",
    )
    monkeypatch.setattr(
        training_judge, "check_energy", lambda req: SimpleNamespace(to_dict=lambda: req)
    )
    req = training_judge.conservation(
        "model BenchModel end BenchModel;", energy, 5, 100, integrated=True
    )
    assert req["model"] == "C5tWorkAudit" and req["rel_tol"] == 0.001
    assert req["solver"]["n_points"] == 8 * 99 + 1
    assert req["modelica_file"]["outputs"]["workIn"] == "J"
    src = (tmp_path / "judged.mo").read_text()
    assert "der(workOut) = friction + load;" in src
    assert src.index("end EnergyCheck;") < src.index("output Real workIn")


def test_integrated_mount_and_pin(tmp_path):
    from c5t.verification.checkrun.pc import source_hash

    cfg = config(tmp_path)
    cfg.update(source_root=str(tmp_path), omlib="/omlib")
    tree = tmp_path / "src/c5t"
    for name in (
        "core",
        "verification/packs/data",
        "verification/packs/model",
        "verification/checkrun",
    ):
        (tree / name).mkdir(parents=True)
    before = source_hash(cfg)
    (tree / "verification/packs/model/x.py").write_text('"""Example."""')
    assert source_hash(cfg) != before
    assert "/opt/c5t/" not in str(command(cfg, "agent"))
    args = command(cfg, "validator")
    assert "PYTHONPATH=/opt/c5t/src" in args
    assert sum("dst=/opt/c5t/src/c5t/" in s and s.endswith(",readonly") for s in args) == 4
