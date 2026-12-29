"""Tests for message handling: user text, turn key, checks, prompt rendering."""

from __future__ import annotations

import pytest

from c5t.execution.gateway import messages as m


def test_text_of_joins_text_parts_and_skips_images() -> None:
    message = {
        "role": "user",
        "content": [
            {"type": "text", "text": "first"},
            {"type": "image_url", "image_url": {"url": "x"}},
            {"type": "text", "text": "second"},
        ],
    }
    assert m.text_of(message) == "first\nsecond"
    assert m.text_of({"role": "assistant", "content": None}) == ""


def test_turn_key_is_stable_across_tool_follow_ups() -> None:
    turn = [{"role": "system", "content": "s"}, {"role": "user", "content": "fix the test"}]
    follow = [
        *turn,
        {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
        {"role": "tool", "content": "ok", "tool_call_id": "1"},
    ]
    next_turn = [*follow, {"role": "user", "content": "now the docs"}]
    assert m.turn_key(turn) == m.turn_key(follow)
    assert m.turn_key(next_turn) != m.turn_key(turn)
    assert m.last_user_text(follow) == "fix the test"


@pytest.mark.parametrize(
    "bad",
    [None, [], ["text"], [{"content": "no role"}], [{"role": "system", "content": "s"}]],
)
def test_check_refuses_bad_messages(bad: object) -> None:
    with pytest.raises(m.BadMessages):
        m.check(bad)


def test_render_prompt_single_and_transcript() -> None:
    assert m.render_prompt([{"role": "user", "content": "hello"}], 100) == "hello"
    convo = [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "q2"},
    ]
    assert m.render_prompt(convo, 1000) == (
        "System:\nbe brief\n\nUser:\nq1\n\nAssistant:\na1\n\nUser:\nq2"
    )


def test_render_prompt_cut_keeps_the_newest_text() -> None:
    convo = [{"role": "user", "content": "old " * 200}, {"role": "user", "content": "NEWEST"}]
    out = m.render_prompt(convo, 100)
    assert len(out) <= 100
    assert out.startswith(m.CUT_MARK)
    assert out.endswith("NEWEST")


def test_shorten_middle_keeps_both_ends() -> None:
    text = "A" * 50 + "B" * 50
    out = m.shorten_middle(text, 30)
    assert out.startswith("A") and out.endswith("B")
    assert len(out) <= 30
    assert m.shorten_middle("short", 30) == "short"
