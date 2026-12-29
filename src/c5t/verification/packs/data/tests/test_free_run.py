"""Measure transformed diagnostic rates on oversampled coloured noise and omitted dynamics."""

import numpy as np

from c5t.verification.packs.data.free_run import diagnose
from c5t.verification.packs.data.tests.test_structure import _case


def test_planted():
    for kind in ("right", "missing", "lag"):
        count = 0
        for seed in range(100, 200):
            t, e, x, noise = _case(seed, kind)
            result = diagnose(t, e, x, 0.5 * x["i"], noise, 100)
            count += int(result["suspect"])
        print(kind, count, "/100")
        assert count <= 1 if kind == "right" else count >= 80
        assert set(result["transforms"]) == {"difference", "detrended"}
        assert all(0 <= r["share"] <= 1.000001 for r in result["attribution"]["regimes"])


def test_bias():
    t = np.arange(100.0)
    r = diagnose(t, 2 * t + 1, {"u": t}, t)
    assert np.isclose(r["attribution"]["slope"]["value"], 2)


def test_task_filters():
    t = np.arange(128.0) / 128
    y = np.sin(t * 20)
    r = diagnose(t, y**2, {"u": y}, y, task="tanks")
    assert {x["regime"] for x in r["attribution"]["regimes"]} == {
        "filling",
        "draining",
        "high_level",
        "near_empty",
        "fast_input",
        "peak_input",
    }


def test_no_rest_record():
    for kind in ("right", "missing", "lag"):
        count = 0
        for seed in range(400, 500):
            t, e, x, _ = _case(seed, kind)
            result = diagnose(t, e, x, 0.5 * x["i"])
            assert result["noise_reference"] == "low_drive_variation"
            count += int(result["suspect"])
        print(kind, count, "/100 inferred")
        assert count <= 1 if kind == "right" else count >= 80


def test_overflow_hint():
    t = np.arange(200.0)
    y = np.sin(t / 12)
    error = (y > 0.95).astype(float)
    r = diagnose(t, error, {"u": np.ones_like(t)}, y, task="tanks")
    hints = r["attribution"]["tank_hypotheses"]
    assert hints["requires_block_validation"]
    assert hints["ranked"][0]["regime"] == "high_level"
    assert hints["ranked"][0]["relative_mse"] > 5
