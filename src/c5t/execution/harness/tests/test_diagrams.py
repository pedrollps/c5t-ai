"""Plan diagrams: checked and drawn before the OK, errors block it, the OK names the pictures."""

import json
import os
import shutil
import stat
import sys

import pytest

from c5t.core.run_folder import RunError, RunFolder
from c5t.execution.harness import diagrams, plan_gate

PLAN = """# Re-engage within the deadline

## Views
### What changes: a fast path beside the ramp
```d2
ecu: Clutch controller {class: [service; changed]}
judge: c5t judge {class: [service]}
judge -> ecu: reads the trace
```

## Steps
1. Add the fast path
   - touches: ecu
"""

FAKE = """#!{python}
import json, os, pathlib, sys
args = sys.argv[1:]
if args[0] == "check":
    bad = os.environ.get("FAKE_ARCHITECT_ERROR")
    issues = [{{"severity": "error", "message": bad}}] if bad else []
    print(json.dumps({{"issues": issues}}))
    sys.exit(1 if bad else 0)
out = pathlib.Path(args[args.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "V1.svg").write_text("<svg/>")
"""


@pytest.fixture
def run(tmp_path):
    return RunFolder.create(tmp_path / "runs")


@pytest.fixture
def fake_architect(tmp_path, monkeypatch):
    path = tmp_path / "architect"
    path.write_text(FAKE.format(python=sys.executable), "utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("C5T_ARCHITECT", str(path))
    return path


def test_a_plan_without_views_needs_no_diagrams(run, monkeypatch) -> None:
    monkeypatch.setenv("C5T_ARCHITECT", "no-such-architect")
    plan_gate.set_plan(run, "# A plan\n\n1. do it\n")
    assert plan_gate.approve(run, "Owner")["diagrams"]["status"] == "no views in the plan"


def test_without_architect_the_ok_says_not_drawn(run, monkeypatch) -> None:
    monkeypatch.setenv("C5T_ARCHITECT", "no-such-architect")
    plan_gate.set_plan(run, PLAN)
    assert "not drawn" in plan_gate.approve(run, "Owner")["diagrams"]["status"]


@pytest.mark.skipif(os.name == "nt", reason="the fake architect is a script with a #! line")
def test_drawn_diagrams_are_hashed_into_the_ok(run, fake_architect) -> None:
    assert fake_architect.is_file()
    plan_gate.set_plan(run, PLAN)
    record = json.loads((run.path / diagrams.FILE).read_text("utf-8"))
    assert record["status"] == "drawn" and "V1.svg" in record["svg_sha256"]
    ok = plan_gate.approve(run, "Owner")
    assert ok["diagrams"]["status"] == "drawn" and ok["diagrams"]["diagrams_sha256"]


@pytest.mark.skipif(os.name == "nt", reason="the fake architect is a script with a #! line")
def test_errors_in_the_views_block_the_ok(run, fake_architect, monkeypatch) -> None:
    assert fake_architect.is_file()
    monkeypatch.setenv("FAKE_ARCHITECT_ERROR", 'Step 1 touches "ramp", not in any view')
    plan_gate.set_plan(run, PLAN)
    with pytest.raises(RunError, match="touches"):
        plan_gate.approve(run, "Owner")
    assert not (run.path / plan_gate.OK_FILE).exists()


@pytest.mark.skipif(
    not (shutil.which("architect") and shutil.which("d2")),
    reason="herdr-architect and d2 are installed only by the Pop setup",
)
def test_with_the_real_architect(run, monkeypatch) -> None:
    monkeypatch.delenv("C5T_ARCHITECT", raising=False)
    plan_gate.set_plan(run, PLAN)
    assert plan_gate.approve(run, "Owner")["diagrams"]["status"] == "drawn"
