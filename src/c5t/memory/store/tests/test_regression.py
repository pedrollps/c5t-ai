"""The 165 work-style questions as a regression set.

SYNTHETIC: items and questions written on 2026-12-22 for the F4 benchmark,
modeled on an eCVT project (see tools/workflow_source.py). The locked numbers are the
F4 benchmark's layered prototype with the glossary at cut-off 0.5; this pack must give
exactly the same answers. They show the design works on made-up data, not on real data.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from c5t.memory.store.config import MemoryConfig
from c5t.memory.store.glossary import Glossary
from c5t.memory.store.tests.conftest import ROOT, WORKFLOW
from c5t.memory.store.tune import evaluate, load_items, load_questions, sweep


@pytest.fixture(scope="module")
def workflow():
    items = load_items(str(WORKFLOW / "items.json"))
    questions = load_questions(str(WORKFLOW / "questions.json"))
    glossary = Glossary.from_toml(WORKFLOW / "glossary.toml")
    # spelling off: these are the F4 benchmark prototype's numbers, which had no spelling fix
    return items, questions, MemoryConfig(glossary=glossary, spelling=False)


def test_set_size(workflow) -> None:
    items, questions, _ = workflow
    assert (len(items), len(questions)) == (376, 165)
    note = json.loads((WORKFLOW / "questions.json").read_text("utf-8"))["note"]
    assert "SYNTHETIC" in note


def test_locked_numbers_at_default_cutoff(workflow) -> None:
    items, questions, config = workflow
    result = evaluate(items, questions, config)
    overall = {k: result["overall"][k] for k in ("acc@1", "hit@5", "wrong@1", "abstained")}
    assert overall == {"acc@1": 0.8, "hit@5": 0.8364, "wrong@1": 0.0424, "abstained": 0.3333}
    by_type = {k: v["acc@1"] for k, v in result["by_type"].items()}
    assert by_type == {
        "exact_key": 1.0,
        "id": 1.0,
        "paraphrase": 0.3333,
        "paraphrase2": 0.7143,
        "repeat_verbatim": 0.7667,
        "superseded": 0.625,
        "unanswerable": 0.9667,
    }


def test_invariants(workflow) -> None:
    items, questions, config = workflow
    result = evaluate(items, questions, config)
    assert result["overall"]["stale@1"] == 0.0  # a superseded value is never the answer
    assert result["layers"]["exact_key"] == {"L2": 30}
    assert result["layers"]["id"] == {"L2": 30}
    assert result["overall"]["wrong@1"] <= 0.05


def test_glossary_and_cutoff_matter(workflow) -> None:
    items, questions, config = workflow
    bare = evaluate(items, questions, replace(config, glossary=Glossary()))
    assert bare["overall"]["acc@1"] == 0.7515
    no_cut = evaluate(items, questions, replace(config, not_found_cutoff=0.0))
    assert no_cut["overall"]["acc@1"] == 0.7758
    assert no_cut["by_type"]["unanswerable"]["acc@1"] == 0.2667


def test_the_spelling_fix_is_never_worse_here(workflow) -> None:
    items, questions, config = workflow
    for setup in (
        config,
        replace(config, glossary=Glossary()),
        replace(config, not_found_cutoff=0),
    ):
        off = evaluate(items, questions, setup)["overall"]
        on = evaluate(items, questions, replace(setup, spelling=True))["overall"]
        assert on["acc@1"] >= off["acc@1"] and on["wrong@1"] <= off["wrong@1"]


def test_sweep_abstains_more_as_the_cutoff_rises(workflow) -> None:
    items, questions, config = workflow
    runs = sweep(items, questions, config, [0.0, 0.25, 0.34, 0.5, 0.75])
    abstained = [r["overall"]["abstained"] for r in runs]
    assert abstained == sorted(abstained)
    assert [r["cutoff"] for r in runs] == [0.0, 0.25, 0.34, 0.5, 0.75]


def test_fixture_regenerates_byte_for_byte(tmp_path) -> None:
    import runpy

    module = runpy.run_path(str(ROOT / "tools" / "make_workflow_fixture.py"))
    module["main"](tmp_path)
    for name in ("items.json", "questions.json", "glossary.toml"):
        assert (tmp_path / name).read_bytes() == (WORKFLOW / name).read_bytes(), name
