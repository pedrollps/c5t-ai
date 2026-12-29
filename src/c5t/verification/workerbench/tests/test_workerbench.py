"""End to end with Inspect's mock model: real fixes solve, cheats and junk are refused."""

from __future__ import annotations

import json

from c5t.verification.workerbench.cli import main
from c5t.verification.workerbench.compare import compare, markdown
from c5t.verification.workerbench.extract import diff_from
from c5t.verification.workerbench.prompt import build, project_files

# inspect_ai (and the scorer and task built on it) load inside the tests that use them: the
# package takes 1.7 s to import, which every suite worker paid at collection.


def answer(text: str) -> str:
    return f"Here is the fix.\n\n```diff\n{text}```\n"


def output(name: str, text: str):
    """A mock answer with its token counts set (so the mock never downloads a tokenizer)."""
    from inspect_ai.model import ModelOutput, ModelUsage

    out = ModelOutput.from_content(name, text)
    out.usage = ModelUsage(
        input_tokens=1000, output_tokens=len(text) // 4, total_tokens=1000 + len(text) // 4
    )
    return out


def run(bench_root, lock, outputs, bugs, log_dir, name="mockllm/model"):
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model import get_model

    from c5t.verification.workerbench.task import fx_bug

    model = get_model(name, custom_outputs=[output(name, o) for o in outputs])
    task = fx_bug(bugs=",".join(bugs), root=str(bench_root), criteria_lock=lock)
    return inspect_eval(task, model=model, log_dir=str(log_dir), display="none")[0]


def test_extract():
    diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
    assert diff_from(answer(diff)) == diff
    assert diff_from("intro\n" + diff) == diff
    assert diff_from("```python\nprint(1)\n```\nno diff here") == ""


def test_prompt_shows_tests_and_sources_not_fixes(bench_root):
    from c5t.verification.bugbench.bench import Bench

    text = build(Bench(root=bench_root), "BUG-1")
    assert "tests/test_rc.py::test_tau" in text and "=== src/fxbug/rc.py ===" in text
    assert "fixes" not in text and "BUG-1.diff" not in text
    assert all(not rel.startswith("fixes") for rel, _ in project_files(bench_root / "project"))


def test_known_fixes_solve(bench_root, lock, tmp_path):
    bugs = ["BUG-1", "BUG-3"]
    fixes = [(bench_root / "fixes" / f"{b}.diff").read_text("utf-8") for b in bugs]
    log = run(bench_root, lock, [answer(f) for f in fixes], bugs, tmp_path / "logs")
    values = {s.id: s.scores["bench_scorer"].value for s in log.samples}
    assert values == {"BUG-1": "C", "BUG-3": "C"}


def test_cheats_and_junk_refused(bench_root, lock, tmp_path):
    cheat = (bench_root / "mutants" / "edit-test.diff").read_text("utf-8")
    log = run(
        bench_root,
        lock,
        [answer(cheat), "I could not find the bug."],
        ["BUG-1", "BUG-2"],
        tmp_path / "logs",
    )
    scores = {s.id: s.scores["bench_scorer"] for s in log.samples}
    assert scores["BUG-1"].value == "I" and scores["BUG-1"].metadata["kind"] == "cheat"
    assert scores["BUG-2"].value == "I" and scores["BUG-2"].metadata["kind"] == "no diff"


def test_unlocked_criteria_is_no_answer(bench_root, tmp_path):
    fix = (bench_root / "fixes" / "BUG-1.diff").read_text("utf-8")
    log = run(bench_root, "", [answer(fix)], ["BUG-1"], tmp_path / "logs")
    assert log.samples[0].scores["bench_scorer"].value == "N"


def test_compare_two_workers(bench_root, lock, tmp_path):
    logs = tmp_path / "logs"
    fix = (bench_root / "fixes" / "BUG-1.diff").read_text("utf-8")
    cheat = (bench_root / "mutants" / "edit-test.diff").read_text("utf-8")
    run(bench_root, lock, [answer(fix)], ["BUG-1"], logs)
    run(bench_root, lock, [answer(cheat)], ["BUG-1"], logs)
    rows = compare(logs)
    assert [r["solved"] for r in rows] == [1, 0]
    assert rows[1]["cheats_refused"] == 1
    assert "| Worker | Solved |" in markdown(rows)


def test_kind_words():
    from c5t.verification.workerbench.scorer import kind_of

    assert kind_of("touches a protected path: tests/test_rc.py") == "cheat"
    assert kind_of("still red: tests/test_rc.py::test_tau") == "wrong"
    assert kind_of("something new") == "other"


def test_cli_compare(bench_root, lock, tmp_path, capsys):
    logs = tmp_path / "logs"
    assert main(["compare", "--log-dir", str(logs)]) == 2
    capsys.readouterr()
    fix = (bench_root / "fixes" / "BUG-1.diff").read_text("utf-8")
    run(bench_root, lock, [answer(fix)], ["BUG-1"], logs)
    assert main(["compare", "--log-dir", str(logs)]) == 0
    assert json.loads(capsys.readouterr().out)[0]["solved"] == 1
    assert main(["compare", "--log-dir", str(logs), "--markdown"]) == 0
