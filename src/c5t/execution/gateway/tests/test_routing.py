"""Tests for the routing rules: helper, pinned, rule, router, fallback, reviewer."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from c5t.execution.gateway.router import RouterClient
from c5t.execution.gateway.routing import Chooser, Decision, PinStore
from c5t.execution.gateway.tests.conftest import FakeLlama, make_config, user


def _chooser(tmp_path: Path, llama: FakeLlama, **kw) -> Chooser:
    config = make_config(tmp_path, **kw)
    router = RouterClient(config.router, config.models, transport=httpx.MockTransport(llama))
    return Chooser(config, router)


def test_helper_call_skips_the_router(tmp_path: Path) -> None:
    llama = FakeLlama()
    decision, answer = _chooser(tmp_path, llama).decide(user("@cloud review the diff"))
    assert (decision.kind, decision.helper, decision.source) == ("helper", "cloud", "helper")
    assert decision.model == "large" and decision.text == "review the diff"
    assert answer is None and llama.requests == []


def test_other_at_words_are_plain_text(tmp_path: Path) -> None:
    decision, _ = _chooser(tmp_path, FakeLlama("small", 0.9)).decide(user("@src explain this"))
    assert decision.kind == "worker" and decision.source == "router"


def test_rule_wins_before_router(tmp_path: Path) -> None:
    llama = FakeLlama("small", 0.99)
    decision, answer = _chooser(tmp_path, llama).decide(user("/big rewrite the solver"))
    assert (decision.model, decision.source) == ("big", "rule")
    assert answer is None and llama.requests == []


def test_router_pick_and_pin(tmp_path: Path) -> None:
    llama = FakeLlama("big", 0.9)
    chooser = _chooser(tmp_path, llama)
    turn = user("change the model")
    first, answer = chooser.decide(turn)
    assert (first.model, first.source, first.confidence) == ("big", "router", 0.9)
    assert answer is not None
    follow = [*turn, {"role": "assistant", "content": "ok"}, {"role": "tool", "content": "r"}]
    llama.model = "small"
    again, answer2 = chooser.decide(follow)
    assert (again.model, again.source) == ("big", "pinned")
    assert answer2 is None and len(llama.requests) == 1


def test_low_confidence_falls_back(tmp_path: Path) -> None:
    decision, _ = _chooser(tmp_path, FakeLlama("big", 0.3)).decide(user("hm"))
    assert (decision.model, decision.source) == ("small", "fallback")
    assert decision.reason == "router_low_confidence"
    assert decision.confidence == 0.3


def test_router_down_falls_back(tmp_path: Path) -> None:
    llama = FakeLlama()
    llama.error = httpx.ConnectError("refused")
    decision, _ = _chooser(tmp_path, llama).decide(user("hi"))
    assert (decision.model, decision.source) == ("small", "fallback")
    assert decision.reason.startswith("router_down")


def test_reviewer_is_never_the_author(tmp_path: Path) -> None:
    chooser = _chooser(tmp_path, FakeLlama())
    assert chooser.reviewer_for("small").model == "big"
    assert chooser.reviewer_for("big").model == "small"
    assert chooser.reviewer_for("someone-else").model == "big"


def test_reviewer_needs_a_second_model(tmp_path: Path) -> None:
    chooser = _chooser(tmp_path, FakeLlama())
    chooser.config = chooser.config.__class__(
        **{**chooser.config.__dict__, "models": chooser.config.models[:1], "rules": ()}
    )
    with pytest.raises(ValueError, match="other than the author"):
        chooser.reviewer_for("small")


def test_pin_store_is_bounded() -> None:
    pins = PinStore(limit=2)
    for key in ("a", "b", "c"):
        pins.put(key, Decision("worker", key, "router"))
    assert pins.get("a") is None
    assert pins.get("c") is not None


def test_decision_record_hides_text() -> None:
    record = Decision("worker", "m", "rule", "k" * 64, text="secret plan").record()
    assert "text" not in record and "turn_key" not in record
