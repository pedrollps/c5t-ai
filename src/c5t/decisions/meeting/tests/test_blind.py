"""Tests for the blind review panel: aliases, no own work, names cut, reveal only at the end."""

from __future__ import annotations

import pytest

from c5t.decisions.meeting.blind import BlindPanel, Work, check_reveal
from c5t.decisions.meeting.errors import RuleError

WORKS = (
    Work("pi", "qwen-coder", "Qwen-Coder here.\nFix: clamp the duty cycle to 0.95."),
    Work("codex", "astra", "Codex [ASTRA]\nFix: saturate the PWM in the ISR. - Codex"),
    Work("helper", "cloud-large", "Fix: add an anti-windup term."),
)
PANEL = {"helper-r": "cloud-large", "codex-r": "astra"}


def test_packets_hide_authors_and_skip_own_work() -> None:
    panel = BlindPanel(WORKS, PANEL)
    packet = panel.packet("helper-r")
    assert len(packet) == 2
    text = " ".join(p["text"] for p in packet)
    for name in ("Qwen", "qwen-coder", "Codex", "ASTRA", "cloud-large"):
        assert name.lower() not in text.lower()
    assert "anti-windup" not in text  # its own model's work
    assert {p["alias"] for p in panel.packet("codex-r")} <= {"A", "B", "C"}


def test_reveal_waits_for_every_vote_and_matches_the_commitment() -> None:
    panel = BlindPanel(WORKS, PANEL)
    commitment = panel.commitment()
    for reviewer in PANEL:
        for item in panel.packet(reviewer)[:-1]:
            panel.vote(reviewer, item["alias"], "revise", "needs a test")
    with pytest.raises(RuleError, match="missing"):
        panel.reveal()
    for reviewer in PANEL:
        last = panel.packet(reviewer)[-1]["alias"]
        panel.vote(reviewer, last, "accept", "clear and tested")
    revealed = panel.reveal()
    assert check_reveal(revealed, commitment)
    models = sorted(w["model"] for w in revealed["map"].values())
    assert models == ["astra", "cloud-large", "qwen-coder"]
    revealed["map"]["A"]["model"] = "swapped"
    assert not check_reveal(revealed, commitment)


def test_vote_rules() -> None:
    panel = BlindPanel(WORKS, PANEL)
    own = next(a for a, n in panel._alias.items() if WORKS[n].model == "cloud-large")
    with pytest.raises(RuleError, match="not given"):
        panel.vote("helper-r", own, "accept", "mine")
    other = panel.packet("helper-r")[0]["alias"]
    with pytest.raises(RuleError, match="reason"):
        panel.vote("helper-r", other, "accept", " ")
    with pytest.raises(RuleError, match="verdict"):
        panel.vote("helper-r", other, "great", "x")
    panel.vote("helper-r", other, "reject", "wrong sign")
    with pytest.raises(RuleError, match="already"):
        panel.vote("helper-r", other, "accept", "changed my mind")
    with pytest.raises(RuleError, match="not on the panel"):
        panel.packet("stranger")
    with pytest.raises(RuleError, match="nothing to review"):
        BlindPanel(WORKS[:1], {"pi-r": "qwen-coder"})
